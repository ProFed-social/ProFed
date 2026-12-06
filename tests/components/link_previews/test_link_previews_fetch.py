# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import httpx
import pytest
from unittest.mock import AsyncMock, patch
from profed.components.link_previews import fetch


LINK = "https://news.example/a"


def a_response(status_code=200, markup="", headers=None, url=LINK) -> httpx.Response:
    return httpx.Response(status_code,
                          text=markup,
                          headers={"content-type": "text/html; charset=utf-8", **(headers or {})},
                          request=httpx.Request("GET", url))


def a_page(title="Ein Titel", description="Eine Beschreibung", icon='<link rel="icon" href="/i.png">') -> str:
    return (f"<html><head><title>{title}</title>"
            f'<meta name="description" content="{description}">'
            f"{icon}</head><body>text</body></html>")


def test_a_page_with_title_and_description_becomes_a_card():
    card = fetch.card_of(a_page(), LINK)

    assert card == {"version": "1.0",
                    "type": "link",
                    "url": LINK,
                    "provider_name": "news.example",
                    "title": "Ein Titel",
                    "description": "Eine Beschreibung",
                    "icon_url": "https://news.example/i.png"}


def test_a_title_alone_is_enough_for_a_card():
    card = fetch.card_of("<html><head><title>T</title></head></html>", LINK)

    assert card is not None
    assert "description" not in card and "icon_url" not in card


def test_a_page_without_title_and_description_has_no_card():
    assert fetch.card_of('<html><head><link rel="icon" href="/i.png"></head><body>text</body></html>', LINK) is None
    assert fetch.card_of("", LINK) is None


def test_whitespace_in_the_title_is_collapsed():
    card = fetch.card_of("<html><head><title>  Ein\n  Titel  </title></head></html>", LINK)

    assert card is not None and card["title"] == "Ein Titel"


def test_a_relative_icon_is_resolved_against_the_page():
    card = fetch.card_of(a_page(icon='<link rel="icon" href="icons/i.png">'), "https://news.example/dir/page")

    assert card is not None and card["icon_url"] == "https://news.example/dir/icons/i.png"


def test_a_multi_valued_icon_relation_is_still_an_icon():
    card = fetch.card_of(a_page(icon='<link rel="shortcut icon" href="/i.png">'), LINK)

    assert card is not None and card["icon_url"] == "https://news.example/i.png"


def test_a_link_without_a_relation_does_not_break_the_icon_search():
    card = fetch.card_of(a_page(icon='<link href="/x"><link rel="icon" href="/i.png">'), LINK)

    assert card is not None and card["icon_url"] == "https://news.example/i.png"


def test_a_stylesheet_is_not_an_icon():
    card = fetch.card_of(a_page(icon='<link rel="stylesheet" href="/s.css">'), LINK)

    assert card is not None and "icon_url" not in card


def test_an_empty_description_is_left_out():
    card = fetch.card_of(a_page(description=""), LINK)

    assert card is not None and "description" not in card


def test_a_card_carries_the_url_it_was_read_from():
    card = fetch.card_of(a_page(), "https://news.example/a?utm=1")

    assert card is not None and card["url"] == "https://news.example/a?utm=1"


def test_a_missing_page_is_gone():
    assert fetch.classify(a_response(404)).state == "gone"
    assert fetch.classify(a_response(410)).state == "gone"


def test_an_unmodified_page_reports_no_card():
    result = fetch.classify(a_response(304))

    assert (result.state, result.card) == ("unchanged", None)


def test_a_server_error_is_a_failure():
    assert fetch.classify(a_response(500)).state == "failed"
    assert fetch.classify(a_response(403)).state == "failed"


def test_a_read_page_carries_its_validators_and_a_body_hash():
    result = fetch.classify(a_response(markup=a_page(), headers={"etag": '"a"', "last-modified": "Mon, 01 Dec 2026"}))

    assert result.state == "read"
    assert (result.etag, result.last_modified) == ('"a"', "Mon, 01 Dec 2026")
    assert result.content_hash is not None
    assert result.card is not None


def test_the_same_body_hashes_the_same_way():
    assert (fetch.classify(a_response(markup=a_page())).content_hash ==
            fetch.classify(a_response(markup=a_page())).content_hash)


def test_a_body_that_is_not_markup_yields_no_card():
    result = fetch.classify(a_response(markup='{"page": "<title>Nicht unser Titel</title>"}',
                                       headers={"content-type": "application/json"}))

    assert result.state == "read"
    assert result.card is None
    assert result.content_hash is not None


def test_conditional_headers_are_sent_only_when_known():
    assert fetch.conditional_headers(None) == {}
    assert fetch.conditional_headers({"etag": '"a"'}) == {"If-None-Match": '"a"'}
    assert fetch.conditional_headers({"etag": None, "last_modified": "Mon, 01 Dec 2026"}) == \
        {"If-Modified-Since": "Mon, 01 Dec 2026"}


def test_the_user_agent_names_us_and_where_to_complain():
    with patch.object(fetch, "domain", lambda: "profed.test"):
        assert fetch.user_agent() == "ProFed link preview (+https://profed.test/)"


@pytest.mark.asyncio
async def test_a_fetch_asks_conditionally_and_identifies_itself():
    getter = AsyncMock(return_value=a_response(markup=a_page()))

    with patch.object(fetch, "domain", lambda: "profed.test"), \
         patch("profed.components.link_previews.fetch.HttpClient.get", getter):
        assert (await fetch.perform(LINK, {"etag": '"a"'})).state == "read"

    headers = getter.await_args.kwargs["headers"]
    assert headers["If-None-Match"] == '"a"'
    assert headers["User-Agent"].startswith("ProFed link preview")
    assert getter.await_args.kwargs["raise_for_status"] is False


@pytest.mark.asyncio
async def test_a_fetch_that_raises_is_a_failure():
    with patch("profed.components.link_previews.fetch.HttpClient.get",
               AsyncMock(side_effect=httpx.ConnectError("nope"))):
        assert (await fetch.perform(LINK)).state == "failed"
