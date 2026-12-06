# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from bs4 import BeautifulSoup
from profed.components.link_previews import oembed


WATCH = "https://www.youtube.com/watch?v=abc"

PAGE = "https://peertube.example/w/abc"


def soup(markup: str):
    return BeautifulSoup(markup, "html.parser")


def an_answer(**extra) -> dict:
    return {"type": "video",
            "version": "1.0",
            "title": "Ein Video",
            "author_name": "Wer",
            "provider_name": "YouTube",
            "thumbnail_url": "https://i.ytimg.test/x.jpg",
            **extra}


def test_a_known_refuser_has_its_endpoint_without_asking_the_page(component):
    assert oembed.endpoint_for(WATCH) == "https://www.youtube.com/oembed"
    assert oembed.endpoint_for("https://youtu.be/abc") == "https://www.youtube.com/oembed"
    assert oembed.endpoint_for("https://m.youtube.com/watch?v=abc") == "https://www.youtube.com/oembed"


def test_a_host_that_only_ends_in_a_known_name_is_not_that_refuser(component):
    assert oembed.endpoint_for("https://notyoutube.com/watch?v=abc") is None
    assert oembed.endpoint_for("https://news.example/a") is None


def test_the_asked_url_and_the_format_go_into_the_query(component):
    assert oembed.query("https://www.youtube.com/oembed", "https://www.youtube.com/watch?v=a&b=c") == \
        "https://www.youtube.com/oembed?url=https%3A%2F%2Fwww.youtube.com%2Fwatch%3Fv%3Da%26b%3Dc&format=json"


def test_a_query_the_endpoint_already_carries_is_kept(component):
    assert "token=1" in oembed.query("https://host.test/oembed?token=1", PAGE)


def test_a_page_that_announces_oembed_is_followed(component):
    announced = soup('<link rel="alternate" type="application/json+oembed" href="/services/oembed?url=x">')

    assert oembed.discovered_endpoint(announced, PAGE) == "https://peertube.example/services/oembed?url=x"


def test_the_announcement_may_use_the_text_json_spelling(component):
    announced = soup('<link rel="alternate" type="text/json+oembed" href="https://host.test/o">')

    assert oembed.discovered_endpoint(announced, PAGE) == "https://host.test/o"


def test_a_page_without_an_announcement_has_no_endpoint(component):
    assert oembed.discovered_endpoint(soup('<link rel="alternate" type="application/rss+xml" href="/f">'), PAGE) is None
    assert oembed.discovered_endpoint(soup("<html><head></head></html>"), PAGE) is None


def test_an_answer_becomes_a_card(component):
    card = oembed.card_from(an_answer(thumbnail_width=480, width=200, height=113), WATCH)

    assert card is not None
    assert card["version"] == "1.0"
    assert card["url"] == WATCH
    assert (card["type"], card["title"], card["author_name"]) == ("video", "Ein Video", "Wer")
    assert (card["thumbnail_url"], card["thumbnail_width"]) == ("https://i.ytimg.test/x.jpg", 480)
    assert (card["width"], card["height"]) == (200, 113)


def test_an_answer_without_a_title_or_a_player_is_no_card(component):
    assert oembed.card_from({"type": "link", "version": "1.0"}, WATCH) is None
    assert oembed.card_from(None, WATCH) is None
    assert oembed.card_from("nope", WATCH) is None


def test_the_markup_of_an_answer_is_never_kept(component):
    card = oembed.card_from(an_answer(html='<iframe src="https://www.youtube.com/embed/abc"></iframe>'), WATCH)

    assert card is not None
    assert "html" not in card
    assert card["html_src"] == "https://www.youtube-nocookie.com/embed/abc"


def test_a_player_on_a_foreign_host_is_dropped(component):
    card = oembed.card_from(an_answer(html='<iframe src="https://evil.test/embed"></iframe>'), WATCH)

    assert card is not None and "html_src" not in card


def test_a_player_without_a_scheme_we_serve_is_dropped(component):
    assert oembed.embedded("javascript:alert(1)", WATCH) is None
    assert oembed.embedded("//www.youtube.com/embed/abc", WATCH) is None
    assert oembed.embedded(None, WATCH) is None


def test_a_player_on_a_subdomain_of_the_page_is_kept(component):
    assert oembed.embedded("https://player.news.example/x", "https://news.example/a") == \
        "https://player.news.example/x"


def test_youtube_is_embedded_without_cookies(component):
    assert oembed.embedded("https://www.youtube.com/embed/abc", WATCH) == "https://www.youtube-nocookie.com/embed/abc"


def test_tracking_parameters_do_not_survive_into_the_player(component):
    assert oembed.embedded("https://www.youtube.com/embed/abc?feature=oembed&start=30", WATCH) == \
        "https://www.youtube-nocookie.com/embed/abc?start=30"
    assert oembed.embedded("https://open.spotify.test/embed/1?utm_source=oembed", "https://open.spotify.test/1") == \
        "https://open.spotify.test/embed/1"


def test_an_answer_that_is_not_markup_has_no_player(component):
    assert oembed.source_of(None, WATCH) is None
    assert oembed.source_of({"src": "https://www.youtube.com/embed/abc"}, WATCH) is None
    assert oembed.source_of("<p>kein iframe</p>", WATCH) is None

