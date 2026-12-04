# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from profed.components.link_previews.extract import link_urls, object_url


NOTE = "https://remote.example/notes/7"

LINK = "https://news.example/a"

OTHER = "https://news.example/b"


def test_link_urls_reads_every_link_entry_in_order():
    obj = {"attachment": [{"type": "Link", "href": OTHER}, {"type": "Link", "href": LINK}]}

    assert link_urls(obj) == [OTHER, LINK]


def test_link_urls_reports_a_repeated_href_once():
    obj = {"attachment": [{"type": "Link", "href": LINK}, {"type": "Link", "href": LINK}]}

    assert link_urls(obj) == [LINK]


def test_link_urls_skips_what_is_not_a_link():
    obj = {"attachment": [{"type": "Document", "url": LINK, "href": LINK}, {"type": "Link", "href": OTHER}]}

    assert link_urls(obj) == [OTHER]


def test_link_urls_skips_a_link_without_a_usable_href():
    obj = {"attachment": [{"type": "Link"}, {"type": "Link", "href": None}, {"type": "Link", "href": 7}]}

    assert link_urls(obj) == []


def test_link_urls_skips_entries_that_are_not_objects():
    obj = {"attachment": [LINK, 7, None, {"type": "Link", "href": OTHER}]}

    assert link_urls(obj) == [OTHER]


def test_link_urls_reads_a_single_entry_that_is_not_in_a_list():
    assert link_urls({"attachment": {"type": "Link", "href": LINK}}) == [LINK]


def test_link_urls_of_an_object_without_attachments_is_empty():
    assert link_urls({"id": NOTE}) == []
    assert link_urls({"attachment": None}) == []


def test_link_urls_of_something_that_is_not_an_object_is_empty():
    assert link_urls(NOTE) == []
    assert link_urls(None) == []


def test_object_url_is_the_id_of_an_inline_object():
    assert object_url({"type": "Create", "object": {"id": NOTE, "type": "Note"}}) == NOTE


def test_object_url_is_the_id_of_a_tombstone():
    assert object_url({"type": "Delete", "object": {"id": NOTE, "type": "Tombstone"}}) == NOTE


def test_object_url_is_a_referenced_object_itself():
    assert object_url({"type": "Delete", "object": NOTE}) == NOTE


def test_object_url_without_a_usable_object_is_none():
    assert object_url({"type": "Delete"}) is None
    assert object_url({"type": "Create", "object": {"type": "Note"}}) is None
    assert object_url(NOTE) is None

