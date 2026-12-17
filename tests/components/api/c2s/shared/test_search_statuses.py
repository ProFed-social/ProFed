# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest
from unittest.mock import AsyncMock, patch

from profed.components.api.c2s.shared.search.resolvers import resolve_search, statuses


def note():
    return "https://example.com/actors/alice/notes/1"


def viewer():
    return "https://example.com/actors/bob"


def row(visible: bool = True, content: str | None = "<p>hi</p>"):
    return {"mastodon_id": 7, "url": note(), "visible": visible, "content": content}


def looked_up(found):
    storage = AsyncMock()
    storage.get_by_url = AsyncMock(return_value=found)
    return patch.object(statuses.as_objects, "storage", AsyncMock(return_value=storage)), storage


@pytest.mark.asyncio
async def test_a_known_url_finds_its_status_as_the_viewer_may_see_it():
    lookup, storage = looked_up(row())
    with lookup, patch.object(statuses, "make_statuses", AsyncMock(return_value=[{"id": "7"}])) as made:
        result = await resolve_search(note(), t="statuses", viewer=viewer())

    assert result == {"statuses": [{"id": "7"}]}
    storage.get_by_url.assert_awaited_once_with(note(), viewer())
    made.assert_awaited_once_with([row()], viewer())


@pytest.mark.asyncio
async def test_an_unknown_url_finds_nothing():
    lookup, _ = looked_up(None)
    with lookup:
        assert await resolve_search(note(), t="statuses", viewer=viewer()) == {}


@pytest.mark.asyncio
async def test_a_status_the_viewer_may_not_see_is_not_found():
    lookup, _ = looked_up(row(visible=False))
    with lookup:
        assert await resolve_search(note(), t="statuses", viewer=viewer()) == {}


@pytest.mark.asyncio
async def test_a_deleted_status_is_not_found():
    lookup, _ = looked_up(row(content=None))
    with lookup:
        assert await resolve_search(note(), t="statuses", viewer=viewer()) == {}


@pytest.mark.asyncio
async def test_words_are_no_url_and_find_no_status():
    lookup, storage = looked_up(row())
    with lookup:
        assert await resolve_search("hello world", t="statuses", viewer=viewer()) == {}

    storage.get_by_url.assert_not_awaited()

