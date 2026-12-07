# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest

from profed.components.client.templating import STANDARD_TEMPLATES, build_environment
from profed.models.mastodon import preview_card


def _card(**overrides):
    return preview_card({"url": "https://news.example/a-story",
                         "title": "A story",
                         "description": "What happened and why it matters.",
                         "provider_name": "News Example",
                         "thumbnail_url": "https://news.example/a-story.jpg",
                         "type": "link",
                         **overrides})


def _player_card():
    return _card(type="video", html_src="https://video.example/embed/1", width=1280, height=720)


def _status(card):
    return {"id": "1",
            "visibility": "public",
            "content": '<p>Look at <a href="https://news.example/a-story">this</a></p>',
            "created_at": "2026-01-01T10:00:00.000Z",
            "url": "https://example.com/@alice/1",
            "uri": "https://example.com/actors/alice/notes/1",
            "tags": [],
            "media_attachments": [],
            "card": card,
            "account": {"url": "https://example.com/@alice",
                        "acct": "alice",
                        "display_name": "Alice",
                        "username": "alice",
                        "avatar": ""}}


@pytest.fixture(autouse=True)
def a_domain(monkeypatch):
    monkeypatch.setattr("profed.components.client.templating.domain", lambda: "example.com")


def _render(card, **context):
    environment = build_environment(STANDARD_TEMPLATES, None)
    return environment.get_template("status.html").render(status=_status(card), **context)


def _rendered_block(card):
    environment = build_environment(STANDARD_TEMPLATES, None)
    return environment.get_template("home.html").render(blocks=[{"parts": [_status(card)],
                                                                 "booster": None,
                                                                 "boosted": [],
                                                                 "cursor": "1"}])


def test_a_status_without_a_card_renders_no_card():
    assert "class=\"card" not in _render(None)


def test_a_card_without_a_url_renders_nothing():
    assert "class=\"card" not in _render(_card(url="", canonical_url=""))


def test_the_card_carries_title_description_and_provider():
    html = _render(_card())

    assert "A story" in html
    assert "What happened and why it matters." in html
    assert "News Example" in html


def test_the_card_links_to_the_target():
    assert 'href="https://news.example/a-story"' in _render(_card())


def test_the_canonical_url_wins_over_the_requested_one():
    html = _render(_card(canonical_url="https://news.example/2026/a-story"))

    assert 'href="https://news.example/2026/a-story"' in html
    assert 'href="https://news.example/a-story"' not in html.split("<aside")[1]


def test_the_outgoing_link_leaks_neither_referrer_nor_opener():
    assert 'rel="noopener noreferrer nofollow"' in _render(_card(thumbnail_url=None))


def test_the_thumbnail_link_leaks_nothing_either():
    assert _render(_card()).count('rel="noopener noreferrer nofollow"') == 2


def test_the_thumbnail_is_shown_and_loaded_lazily():
    html = _render(_card())

    assert 'src="https://news.example/a-story.jpg"' in html
    assert 'loading="lazy"' in html


def test_the_thumbnail_carries_an_empty_alt_because_the_title_says_it():
    assert 'alt=""' in _render(_card())


def test_a_card_without_a_thumbnail_shows_no_image():
    assert "<img" not in _render(_card(thumbnail_url=None)).split("<aside")[1]


def test_the_url_stands_in_for_a_missing_title():
    assert ">https://news.example/a-story<" in _render(_card(title=""))


def test_an_unknown_kind_becomes_a_plain_link():
    assert 'class="card card-link"' in _render(_card(type="poll"))


def test_a_card_without_a_player_offers_no_play_button():
    assert "data-card-player" not in _render(_card())


def test_a_player_is_offered_as_a_button_and_not_as_a_frame():
    html = _render(_player_card())

    assert 'data-card-player="https://video.example/embed/1"' in html
    assert "<iframe" not in html


def test_the_player_box_keeps_the_aspect_ratio_of_the_source():
    assert "--ratio: 1.7778" in _render(_player_card())


def test_a_player_without_dimensions_falls_back_to_the_stylesheet():
    assert "--ratio" not in _render(_card(type="video", html_src="https://video.example/embed/1"))


def test_the_card_is_built_from_the_source_alone_and_not_from_foreign_markup():
    assert preview_card({"url": "https://news.example/a-story", "html": "<script>alert(1)</script>"})["html"] == ""


def test_the_player_markup_of_the_api_is_not_put_into_the_page():
    html = _render({**_player_card(), "html": '<iframe src="https://evil.example/x"></iframe>'})

    assert "evil.example" not in html


def test_a_thread_part_carries_its_card_too():
    assert 'data-card-player="https://video.example/embed/1"' in _rendered_block(_player_card())

