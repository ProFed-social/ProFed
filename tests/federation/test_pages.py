# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from unittest.mock import AsyncMock, Mock, patch

import httpx
import pytest

from profed.federation import pages


NOTE = "https://remote.example/notes/7"

REPLIES = f"{NOTE}/replies"

CHILD = "https://other.example/notes/3"


def _item(n):
    return {"id": f"https://r.example/notes/{n}", "type": "Note"}


def test_a_url_is_its_own_link():
    assert pages.link_of(REPLIES) == REPLIES


def test_an_object_is_linked_by_its_id():
    assert pages.link_of({"id": REPLIES, "type": "Collection"}) == REPLIES


def test_what_carries_no_url_has_no_link():
    assert pages.link_of({"type": "Collection"}) is None
    assert pages.link_of({"id": ""}) is None
    assert pages.link_of("") is None
    assert pages.link_of(None) is None
    assert pages.link_of(42) is None


def test_the_links_of_a_page_come_in_order():
    assert pages.links_of([CHILD, {"id": NOTE}, None, "", 42]) == [CHILD, NOTE]


def test_the_first_named_collection_wins():
    obj = {"emojiReactions": f"{NOTE}/emojiReactions", "likes": f"{NOTE}/likes"}

    assert pages.url_of(obj, ("emojiReactions", "likes")) == f"{NOTE}/emojiReactions"


def test_a_later_name_is_taken_when_the_first_is_missing():
    assert pages.url_of({"likes": f"{NOTE}/likes"}, ("emojiReactions", "likes")) == f"{NOTE}/likes"


def test_an_object_without_the_named_collections_has_nothing_to_fetch():
    assert pages.url_of({"id": NOTE}, ("replies",)) is None


def test_the_total_is_read_when_it_is_a_count():
    assert pages.total_of({"totalItems": 7}) == 7


def test_a_nonsense_total_is_ignored():
    assert pages.total_of({"totalItems": -1}) is None
    assert pages.total_of({"totalItems": "many"}) is None
    assert pages.total_of({}) is None


def test_a_page_yields_its_items_and_the_next_url():
    page = {"orderedItems": [_item(1)], "next": f"{REPLIES}?page=true&before=5"}

    items, following = pages.page_of(page)

    assert items == [_item(1)]
    assert following == f"{REPLIES}?page=true&before=5"


def test_a_page_may_use_items_instead_of_ordered_items():
    assert pages.page_of({"items": [_item(1)]})[0] == [_item(1)]


def test_the_last_page_points_nowhere():
    assert pages.page_of({"orderedItems": [_item(1)]})[1] is None


def test_a_page_of_urls_is_kept_as_it_is():
    assert pages.page_of({"items": [CHILD, NOTE]})[0] == [CHILD, NOTE]


def test_a_page_of_nonsense_is_a_page_without_items():
    assert pages.page_of({"orderedItems": "not a list"})[0] == []
    assert pages.page_of({})[0] == []


def test_a_collection_that_points_at_its_first_page_yields_no_items_yet():
    assert pages.start_of({"totalItems": 3, "first": f"{REPLIES}?page=true"}) == ([], f"{REPLIES}?page=true")


def test_an_embedded_first_page_is_read_right_away():
    collection = {"totalItems": 1, "first": {"orderedItems": [_item(1)], "next": None}}

    assert pages.start_of(collection) == ([_item(1)], None)


def test_a_collection_that_carries_its_items_needs_no_page():
    assert pages.start_of({"totalItems": 1, "orderedItems": [_item(1)]}) == ([_item(1)], None)


def test_reading_stops_when_the_announced_total_is_reached():
    assert pages.enough(seen=7, pages=1, total=7, max_pages=500) is True


def test_reading_goes_on_while_the_total_is_not_reached():
    assert pages.enough(seen=3, pages=1, total=7, max_pages=500) is False


def test_reading_stops_at_the_page_limit_without_a_total():
    assert pages.enough(seen=100, pages=500, total=None, max_pages=500) is True


def test_reading_goes_on_without_a_total_below_the_limit():
    assert pages.enough(seen=100, pages=1, total=None, max_pages=500) is False


def test_more_than_announced_also_stops_the_reading():
    assert pages.enough(seen=9, pages=1, total=7, max_pages=500) is True


def test_an_answer_that_came_through_is_a_success():
    assert pages.classify(httpx.Response(200)) == "succeeded"


def test_a_collection_that_is_not_there_is_not_found():
    assert pages.classify(httpx.Response(404)) == "not_found"


def test_a_collection_that_is_gone_is_a_tombstone():
    assert pages.classify(httpx.Response(410)) == "tombstone"


def test_everything_else_is_a_failure():
    assert [pages.classify(httpx.Response(status)) for status in (401, 429, 500, 503)] == ["failed"] * 4


def test_a_failure_carries_the_pause_the_server_asked_for():
    assert pages.retry_hint(httpx.Response(429, headers={"retry-after": "120"})) == "120"


def test_an_answer_that_came_through_asks_for_no_pause():
    assert pages.retry_hint(httpx.Response(200, headers={"retry-after": "120"})) is None


@pytest.mark.parametrize("body, state, document", [({"totalItems": 1}, "succeeded", {"totalItems": 1}),
                                                   (["x"], "succeeded", {}),
                                                   ("x", "succeeded", {})])
async def test_a_collection_is_an_object(body, state, document):
    response = Mock(is_success=True, json=Mock(return_value=body))

    with patch.object(pages, "HttpClient", Mock(return_value=Mock(get=AsyncMock(return_value=response)))):
        assert await pages.document_at(REPLIES) == (state, document, None)


async def test_a_collection_nobody_can_read_is_a_failure():
    response = Mock(is_success=True, json=Mock(side_effect=ValueError()))

    with patch.object(pages, "HttpClient", Mock(return_value=Mock(get=AsyncMock(return_value=response)))):
        assert await pages.document_at(REPLIES) == ("failed", {}, None)


async def test_a_collection_is_asked_for_in_the_language_of_the_fediverse():
    get = AsyncMock(return_value=Mock(is_success=True, json=Mock(return_value={})))

    with patch.object(pages, "HttpClient", Mock(return_value=Mock(get=get))):
        await pages.document_at(REPLIES)

    assert get.await_args_list[0].kwargs["headers"] == {"Accept": "application/activity+json"}
    assert get.await_args_list[0].kwargs["raise_for_status"] is False


async def test_what_a_component_asks_for_reaches_the_client():
    get = AsyncMock(return_value=Mock(is_success=True, json=Mock(return_value={})))

    with patch.object(pages, "HttpClient", Mock(return_value=Mock(get=get))):
        await pages.document_at(REPLIES, max_bytes=7)

    assert get.await_args_list[0].kwargs["max_bytes"] == 7

