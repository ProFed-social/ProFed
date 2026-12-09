# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import httpx
import json
import pytest
from bs4 import BeautifulSoup
from unittest.mock import AsyncMock, patch
from profed.components.link_previews import fetch
from profed.components.link_previews.config import cfg
from profed.http.client import ResponseTooLarge


LINK = "https://news.example/a"

WATCH = "https://www.youtube.com/watch?v=abc"

OEMBED = "https://www.youtube.com/oembed?url=https%3A%2F%2Fwww.youtube.com%2Fwatch%3Fv%3Dabc&format=json"

CHALLENGE = ('<!doctype html><meta charset=utf-8>'
             '<meta content="1; url=?trans-rights=human-rights" http-equiv=refresh>'
             '<meta content="light dark" name=color-scheme>'
             '<meta content="width=device-width,initial-scale=1.0" name=viewport>'
             "<title>Cookie monster!</title><body><p>This is an automated check to get rid of most bots. "
             "If you have JavaScript enabled, it should redirect to the real page soon. If you don't, it "
             'still should redirect soon, but you can <a href="?trans-rights=human-rights">click here</a> '
             "if you're fast.</p>"
             '<script>document.cookie="x-robot-challenge-berlin=passed;path=/";window.location.reload();'
             "</script>")


def a_response(status_code=200, markup="", headers=None, url=LINK) -> httpx.Response:
    return httpx.Response(status_code,
                          text=markup,
                          headers={"content-type": "text/html; charset=utf-8", **(headers or {})},
                          request=httpx.Request("GET", url))


def an_answer(payload: dict, url=OEMBED) -> httpx.Response:
    return httpx.Response(200,
                          text=json.dumps(payload),
                          headers={"content-type": "application/json"},
                          request=httpx.Request("GET", url))


def a_page(title="Ein Titel", description="Eine Beschreibung", icon='<link rel="icon" href="/i.png">') -> str:
    return (f"<html><head><title>{title}</title>"
            f'<meta name="description" content="{description}">'
            f"{icon}</head><body>text</body></html>")


def soup(markup: str):
    return BeautifulSoup(markup, "html.parser")


@pytest.fixture(autouse=True)
def a_domain():
    with patch.object(fetch, "domain", lambda: "profed.test"):
        yield


def serving(answers: dict):
    async def answer(url, **arguments):
        return answers[url]

    return patch("profed.components.link_previews.fetch.HttpClient.get", AsyncMock(side_effect=answer))


def test_a_page_with_title_and_description_becomes_a_card(component):
    card = fetch.plain_card(soup(a_page()), LINK)

    assert card == {"version": "1.0",
                    "type": "link",
                    "url": LINK,
                    "provider_name": "news.example",
                    "title": "Ein Titel",
                    "description": "Eine Beschreibung",
                    "icon_url": "https://news.example/i.png"}


def test_a_title_alone_is_not_enough_for_a_card(component):
    assert fetch.plain_card(soup("<html><head><title>T</title></head></html>"), LINK) is None


def test_a_title_with_an_icon_but_no_description_is_still_no_card(component):
    markup = '<html><head><title>T</title><link rel="icon" href="/i.png"></head></html>'

    assert fetch.plain_card(soup(markup), LINK) is None


def test_the_challenge_page_of_a_bot_check_has_no_card(component):
    assert fetch.plain_card(soup(CHALLENGE), LINK) is None


def test_a_description_alone_is_a_card(component):
    card = fetch.plain_card(soup('<html><head><meta name="description" content="D"></head></html>'), LINK)

    assert card is not None and card["description"] == "D" and "title" not in card


def test_a_page_without_title_and_description_has_no_card(component):
    assert fetch.plain_card(soup('<html><head><link rel="icon" href="/i.png"></head></html>'), LINK) is None
    assert fetch.plain_card(soup(""), LINK) is None


def test_whitespace_in_the_title_is_collapsed(component):
    card = fetch.plain_card(soup(a_page(title="  Ein\n  Titel  ")), LINK)

    assert card is not None and card["title"] == "Ein Titel"


def test_a_relative_icon_is_resolved_against_the_page(component):
    card = fetch.plain_card(soup(a_page(icon='<link rel="icon" href="icons/i.png">')), "https://news.example/dir/page")

    assert card is not None and card["icon_url"] == "https://news.example/dir/icons/i.png"


def test_a_multi_valued_icon_relation_is_still_an_icon(component):
    card = fetch.plain_card(soup(a_page(icon='<link rel="shortcut icon" href="/i.png">')), LINK)

    assert card is not None and card["icon_url"] == "https://news.example/i.png"


def test_a_link_without_a_relation_does_not_break_the_icon_search(component):
    card = fetch.plain_card(soup(a_page(icon='<link href="/x"><link rel="icon" href="/i.png">')), LINK)

    assert card is not None and card["icon_url"] == "https://news.example/i.png"


def test_a_stylesheet_is_not_an_icon(component):
    card = fetch.plain_card(soup(a_page(icon='<link rel="stylesheet" href="/s.css">')), LINK)

    assert card is not None and "icon_url" not in card


def test_an_empty_description_does_not_count_as_a_description(component):
    assert fetch.plain_card(soup(a_page(description="")), LINK) is None


def test_a_card_carries_the_url_it_was_read_from(component):
    card = fetch.plain_card(soup(a_page()), "https://news.example/a?utm=1")

    assert card is not None and card["url"] == "https://news.example/a?utm=1"


def test_a_missing_page_is_not_found(component):
    assert fetch.classify(a_response(404), None).state == "not_found"


def test_a_page_that_is_gone_for_good_is_a_tombstone(component):
    assert fetch.classify(a_response(410), None).state == "tombstone"


def test_an_unmodified_page_reports_no_card(component):
    result = fetch.classify(a_response(304), None)

    assert (result.state, result.card) == ("unchanged", None)


def test_a_server_error_is_a_failure(component):
    assert fetch.classify(a_response(500), None).state == "failed"
    assert fetch.classify(a_response(403), None).state == "failed"


def test_a_failure_carries_the_pause_the_server_asked_for(component):
    assert fetch.classify(a_response(429, headers={"retry-after": "120"}), None).retry_after == "120"


def test_an_answer_that_came_through_asks_for_no_pause(component):
    assert fetch.classify(a_response(markup=a_page()), None).retry_after is None


def test_a_read_page_carries_its_validators_and_a_body_hash(component):
    result = fetch.classify(a_response(markup=a_page(), headers={"etag": '"a"', "last-modified": "Mon, 01 Dec 2026"}),
                            {"title": "T"})

    assert result.state == "read"
    assert (result.etag, result.last_modified) == ('"a"', "Mon, 01 Dec 2026")
    assert result.content_hash is not None
    assert result.card == {"title": "T"}


def test_the_same_body_hashes_the_same_way(component):
    assert (fetch.classify(a_response(markup=a_page()), None).content_hash ==
            fetch.classify(a_response(markup=a_page()), None).content_hash)


def test_conditional_headers_are_sent_only_when_known(component):
    assert fetch.conditional_headers(None) == {}
    assert fetch.conditional_headers({"etag": '"a"'}) == {"If-None-Match": '"a"'}
    assert fetch.conditional_headers({"etag": None, "last_modified": "Mon, 01 Dec 2026"}) == \
        {"If-Modified-Since": "Mon, 01 Dec 2026"}


def test_the_user_agent_names_us_and_where_to_complain(component):
    assert fetch.user_agent() == "ProFed link preview (+https://profed.test/)"


@pytest.mark.asyncio
async def test_a_body_that_is_not_markup_yields_no_card(component):
    assert await fetch.page_card(a_response(markup='{"page": "<title>Nicht unser Titel</title>"}',
                                            headers={"content-type": "application/json"}),
                                 LINK) is None


@pytest.mark.asyncio
async def test_a_known_refuser_is_asked_at_its_endpoint_instead_of_its_page(component):
    with serving({OEMBED: an_answer({"type": "video", "version": "1.0", "title": "Ein Video"})}) as getter:
        result = await fetch.perform(WATCH)

    assert [call.args[0] for call in getter.await_args_list] == [OEMBED]
    assert result.state == "read"
    assert result.card is not None and result.card["title"] == "Ein Video"


@pytest.mark.asyncio
async def test_a_refuser_that_answers_with_an_error_is_a_failure(component):
    with serving({OEMBED: httpx.Response(500, request=httpx.Request("GET", OEMBED))}):
        assert (await fetch.perform(WATCH)).state == "failed"


@pytest.mark.asyncio
async def test_a_refuser_that_knows_nothing_about_the_url_is_not_a_missing_page(component):
    with serving({OEMBED: httpx.Response(404, request=httpx.Request("GET", OEMBED))}):
        result = await fetch.perform(WATCH)

    assert (result.state, result.card) == ("read", None)


@pytest.mark.asyncio
async def test_an_answer_that_is_not_json_leaves_the_card_empty(component):
    with serving({OEMBED: a_response(markup="<html>kein json</html>", url=OEMBED)}):
        result = await fetch.perform(WATCH)

    assert (result.state, result.card) == ("read", None)


@pytest.mark.asyncio
async def test_a_page_that_announces_oembed_is_asked_there(component):
    announced = ('<html><head><title>Fallback</title>'
                 '<link rel="alternate" type="application/json+oembed" href="/o?url=x">'
                 "</head></html>")
    endpoint = "https://news.example/o?url=https%3A%2F%2Fnews.example%2Fa&format=json"

    with serving({LINK: a_response(markup=announced),
                  endpoint: an_answer({"type": "rich", "version": "1.0", "title": "Aus oEmbed"},
                                      url=endpoint)}) as getter:
        result = await fetch.perform(LINK)

    assert [call.args[0] for call in getter.await_args_list] == [LINK, endpoint]
    assert result.card is not None and result.card["title"] == "Aus oEmbed"


@pytest.mark.asyncio
async def test_an_announcement_that_leads_nowhere_falls_back_to_the_page(component):
    announced = ('<html><head><title>Fallback</title>'
                 '<meta property="og:title" content="Aus OpenGraph">'
                 '<link rel="alternate" type="application/json+oembed" href="/o">'
                 "</head></html>")
    endpoint = "https://news.example/o?url=https%3A%2F%2Fnews.example%2Fa&format=json"

    refused = httpx.Response(404,
                             text=json.dumps({"type": "link", "version": "1.0", "title": "Fehlerseite"}),
                             headers={"content-type": "application/json"},
                             request=httpx.Request("GET", endpoint))

    with serving({LINK: a_response(markup=announced), endpoint: refused}):
        result = await fetch.perform(LINK)

    assert result.state == "read"
    assert result.card is not None and result.card["title"] == "Aus OpenGraph"


@pytest.mark.asyncio
async def test_open_graph_comes_before_the_plain_title(component):
    markup = ('<html><head><title>Nur der Titel</title>'
              '<meta property="og:title" content="Aus OpenGraph">'
              "</head></html>")

    with serving({LINK: a_response(markup=markup)}):
        result = await fetch.perform(LINK)

    assert result.card is not None and result.card["title"] == "Aus OpenGraph"


@pytest.mark.asyncio
async def test_a_page_without_open_graph_still_gives_its_title(component):
    with serving({LINK: a_response(markup=a_page())}):
        result = await fetch.perform(LINK)

    assert result.card is not None and result.card["title"] == "Ein Titel"


@pytest.mark.asyncio
async def test_a_page_with_nothing_to_show_has_no_card(component):
    with serving({LINK: a_response(markup="<html><body>nur text</body></html>")}):
        result = await fetch.perform(LINK)

    assert (result.state, result.card) == ("read", None)


@pytest.mark.asyncio
async def test_a_fetch_asks_conditionally_and_identifies_itself(component):
    with serving({LINK: a_response(markup=a_page())}) as getter:
        assert (await fetch.perform(LINK, {"etag": '"a"'})).state == "read"

    headers = getter.await_args.kwargs["headers"]
    assert headers["If-None-Match"] == '"a"'
    assert headers["User-Agent"].startswith("ProFed link preview")
    assert getter.await_args.kwargs["raise_for_status"] is False


@pytest.mark.asyncio
async def test_the_endpoint_of_a_refuser_is_asked_conditionally(component):
    with serving({OEMBED: an_answer({"type": "video", "version": "1.0", "title": "V"})}) as getter:
        await fetch.perform(WATCH, {"etag": '"a"'})

    assert getter.await_args.kwargs["headers"]["If-None-Match"] == '"a"'


@pytest.mark.asyncio
async def test_a_followed_announcement_is_asked_unconditionally(component):
    announced = '<html><head><title>T</title><link rel="alternate" type="application/json+oembed" href="/o">'
    endpoint = "https://news.example/o?url=https%3A%2F%2Fnews.example%2Fa&format=json"

    with serving({LINK: a_response(markup=announced),
                  endpoint: an_answer({"type": "rich", "version": "1.0", "title": "O"}, url=endpoint)}) as getter:
        await fetch.perform(LINK, {"etag": '"a"'})

    assert "If-None-Match" not in getter.await_args.kwargs["headers"]


@pytest.mark.asyncio
async def test_a_fetch_that_raises_is_a_failure(component):
    with patch("profed.components.link_previews.fetch.HttpClient.get",
               AsyncMock(side_effect=httpx.ConnectError("nope"))):
        assert (await fetch.perform(LINK)).state == "failed"


@pytest.mark.asyncio
async def test_a_fetch_carries_the_configured_size_limit(component):
    seen = {}

    async def answer(url, **arguments):
        seen.update(arguments)
        return a_response(200, a_page())

    with patch("profed.components.link_previews.fetch.HttpClient.get", AsyncMock(side_effect=answer)):
        await fetch.perform(LINK)

    assert seen["max_bytes"] == cfg["max_bytes"]


@pytest.mark.asyncio
async def test_a_body_over_the_limit_is_a_failure(component):
    with patch("profed.components.link_previews.fetch.HttpClient.get",
               AsyncMock(side_effect=ResponseTooLarge("too much"))):
        assert (await fetch.perform(LINK)).state == "failed"

