# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from profed.components.link_previews.extract import object_url


NOTE = "https://remote.example/notes/7"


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

