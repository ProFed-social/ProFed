# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import httpx
import pytest

from profed.components.reaction_collections import fetch


NOTE = "https://remote.example/notes/7"

REACTIONS = f"{NOTE}/emojiReactions"

LIKES = f"{NOTE}/likes"


def _like(n, object_url=NOTE, **rest):
    return {"id": f"https://r.example/users/bob#react/{n}",
            "type": "Like",
            "actor": "https://r.example/users/bob",
            "object": object_url,
            "content": "🎉",
            **rest}


def test_emoji_reactions_come_before_likes():
    assert fetch.collection_url({"likes": LIKES, "emojiReactions": REACTIONS}) == REACTIONS


def test_likes_are_taken_when_there_are_no_emoji_reactions():
    assert fetch.collection_url({"likes": LIKES}) == LIKES


def test_an_embedded_collection_is_used_by_its_id():
    assert fetch.collection_url({"likes": {"id": LIKES, "type": "OrderedCollection"}}) == LIKES


def test_an_embedded_collection_without_an_id_is_no_use():
    assert fetch.collection_url({"likes": {"type": "OrderedCollection", "totalItems": 3}}) is None


def test_an_object_without_collections_has_nothing_to_fetch():
    assert fetch.collection_url({"id": NOTE, "type": "Note"}) is None


def test_a_reaction_on_this_object_counts():
    assert fetch.reactions_of([_like(1)], NOTE) == [_like(1)]


def test_an_emoji_react_counts_too():
    assert fetch.reactions_of([_like(1, type="EmojiReact")], NOTE) == [_like(1, type="EmojiReact")]


def test_a_reaction_on_another_object_is_not_ours():
    assert fetch.reactions_of([_like(1, object_url="https://elsewhere.example/notes/1")], NOTE) == []


def test_an_embedded_target_is_matched_by_its_id():
    assert fetch.reactions_of([_like(1, object=NOTE)], NOTE) == [_like(1, object=NOTE)]


def test_something_that_is_not_a_reaction_is_dropped():
    assert fetch.reactions_of([_like(1, type="Announce")], NOTE) == []


def test_a_reaction_without_an_actor_is_dropped():
    assert fetch.reactions_of([_like(1, actor="")], NOTE) == []


def test_a_reaction_without_an_id_is_dropped():
    assert fetch.reactions_of([{k: v for k, v in _like(1).items() if k != "id"}], NOTE) == []


def test_an_answer_that_came_through_is_a_success():
    assert fetch.classify(httpx.Response(200)) == "succeeded"


def test_a_collection_that_is_not_there_is_not_found():
    assert fetch.classify(httpx.Response(404)) == "not_found"


def test_a_collection_that_is_gone_is_a_tombstone():
    assert fetch.classify(httpx.Response(410)) == "tombstone"


def test_everything_else_is_a_failure():
    assert [fetch.classify(httpx.Response(status)) for status in (401, 429, 500, 503)] == ["failed"] * 4


def test_a_failure_carries_the_pause_the_server_asked_for():
    assert fetch.retry_hint(httpx.Response(429, headers={"retry-after": "120"})) == "120"


def test_an_answer_that_came_through_asks_for_no_pause():
    assert fetch.retry_hint(httpx.Response(200, headers={"retry-after": "120"})) is None


def test_an_entry_that_is_not_an_object_is_no_reaction():
    assert fetch.reactions_of(["https://r.example/users/bob", None, _like(1)], NOTE) == [_like(1)]


@pytest.mark.parametrize("changes", [{"type": ["x", []]}, {"type": {}}, {"id": []}, {"actor": 17}, {"object": 17}])
def test_a_reaction_of_another_form_is_passed_over(changes):
    assert fetch.reactions_of([{"id": "https://a.test/likes/1",
                                "type": "Like",
                                "actor": "https://a.test/users/1",
                                "object": "https://a.test/notes/1",
                                **changes}],
                              "https://a.test/notes/1") == []

