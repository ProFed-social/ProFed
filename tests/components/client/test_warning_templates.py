# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest
from bs4 import BeautifulSoup
from unittest.mock import patch
from profed.components.client import templating
from profed.components.client.templating import build_environment, standard_templates


def an_image() -> dict:
    return {"type": "image",
            "url": "https://remote.example/a.jpg",
            "preview_url": None,
            "description": None,
            "meta": {"original": {"width": 800, "height": 600}}}


def a_status(**overrides) -> dict:
    return {"id": "1",
            "content": "<p>Hallo Welt</p>",
            "created_at": "2026-01-01T10:00:00.000Z",
            "url": "https://example.com/@alice/1",
            "uri": "https://example.com/actors/alice/notes/1",
            "spoiler_text": "",
            "sensitive": False,
            "media_attachments": [],
            "account": {"url": "https://example.com/@alice",
                        "acct": "alice",
                        "display_name": "Alice",
                        "username": "alice",
                        "avatar": ""},
            **overrides}


@pytest.fixture(autouse=True)
def domain():
    with patch.object(templating, "domain", lambda: "example.com"):
        yield


def _environment():
    return build_environment(standard_templates(), None)


def _status_soup(**overrides):
    rendered = _environment().get_template("status.html").render(status=a_status(**overrides))
    return BeautifulSoup(rendered, "html.parser")


def _block_soup(**overrides):
    block = {"parts": [a_status(**overrides)], "booster": None, "boosted": [], "cursor": "1"}
    render = getattr(_environment().get_template("block.html").module, "timeline_block")
    return BeautifulSoup(render(block), "html.parser")


def _message_soup(**overrides):
    rendered = _environment().get_template("conversation_messages_page.html").render(messages=[a_status(**overrides)],
                                                                                     conversation_id="1")
    return BeautifulSoup(rendered, "html.parser")


def test_a_post_without_a_warning_looks_as_before():
    soup = _status_soup()

    assert soup.select_one("details.warning") is None
    assert soup.select_one(".sensitive-cover") is None
    assert soup.select_one(".e-content") is not None


def test_a_warning_hides_the_text_behind_a_disclosure():
    soup = _status_soup(spoiler_text="Spoiler zur Folge")
    details = soup.select_one("details.warning")
    text = soup.select_one("details.warning .warning-text")

    assert details is not None and text is not None
    assert text.get_text(strip=True) == "Spoiler zur Folge"
    assert soup.select_one("details.warning .e-content") is not None
    assert details.get("open") is None


def test_a_warning_hides_the_media_and_the_cards_as_well():
    soup = _status_soup(spoiler_text="Spoiler",
                        media_attachments=[an_image()],
                        card={"url": "https://news.example/a", "title": "Ein Titel"})

    assert soup.select_one("details.warning .media") is not None
    assert soup.select_one("details.warning .card") is not None


def test_the_expand_buttons_stay_with_the_text_they_belong_to():
    soup = _status_soup(spoiler_text="Spoiler")

    assert soup.select_one("details.warning .show-more") is not None
    assert soup.select_one("details.warning .show-less") is not None


def test_a_warning_is_text_and_stays_text():
    soup = _status_soup(spoiler_text="<b>fett</b>")
    text = soup.select_one(".warning-text")

    assert text is not None and text.get_text(strip=True) == "<b>fett</b>"
    assert soup.select_one(".warning-text b") is None


def test_both_labels_of_the_disclosure_are_in_the_markup():
    soup = _status_soup(spoiler_text="Spoiler")

    assert soup.select_one("summary .warning-more") is not None
    assert soup.select_one("summary .warning-less") is not None


def test_sensitive_media_are_covered_but_the_text_is_not():
    soup = _status_soup(sensitive=True, media_attachments=[an_image()])

    assert soup.select_one(".sensitive-cover .media") is not None
    assert soup.select_one(".sensitive-cover .e-content") is None
    assert soup.select_one("details.warning") is None


def test_the_cover_is_opened_by_a_switch_that_belongs_to_this_post():
    soup = _status_soup(sensitive=True, media_attachments=[an_image()])
    switch = soup.select_one("input.sensitive-switch")
    label = soup.select_one(".sensitive-label")

    assert switch is not None and label is not None
    assert switch["type"] == "checkbox"
    assert switch.get("hidden") is None
    assert label["for"] == switch["id"]


def test_both_labels_of_the_cover_are_in_the_markup():
    soup = _status_soup(sensitive=True, media_attachments=[an_image()])

    assert soup.select_one(".sensitive-label .sensitive-cue") is not None
    assert soup.select_one(".sensitive-label .sensitive-hide") is not None


def test_a_warning_covers_the_media_only_once():
    soup = _status_soup(spoiler_text="Spoiler", sensitive=True, media_attachments=[an_image()])

    assert soup.select_one(".sensitive-cover") is None
    assert soup.select_one("details.warning .media") is not None


def test_a_post_marked_sensitive_without_media_gets_no_empty_cover():
    soup = _status_soup(sensitive=True)

    assert soup.select_one(".sensitive-cover") is None
    assert soup.select_one("input.sensitive-switch") is None


def test_a_thread_part_carries_its_own_warning():
    soup = _block_soup(spoiler_text="Spoiler")

    assert soup.select_one(".thread-part details.warning .e-content") is not None


def test_a_thread_part_covers_its_sensitive_media():
    soup = _block_soup(sensitive=True, media_attachments=[an_image()])

    assert soup.select_one(".thread-part .sensitive-cover .media") is not None


def test_a_chat_message_carries_its_warning():
    soup = _message_soup(spoiler_text="Spoiler")

    assert soup.select_one(".msg-bubble details.warning") is not None


def test_a_chat_message_covers_its_sensitive_media():
    soup = _message_soup(sensitive=True, media_attachments=[an_image()])

    assert soup.select_one(".msg-bubble .sensitive-cover .media") is not None

