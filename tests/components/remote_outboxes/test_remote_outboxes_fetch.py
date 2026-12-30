# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import pytest

from profed.components.remote_outboxes import fetch, instance_key
from profed.components.remote_outboxes.config import cfg
from profed.federation import pages


def public() -> str:
    return "https://www.w3.org/ns/activitystreams#Public"


def mia() -> str:
    return "https://masto.example/users/mia"


def outbox() -> str:
    return f"{mia()}/outbox"


def day(number: int) -> datetime:
    return datetime(2026, 12, number, 12, 0, tzinfo=timezone.utc)


def note(number: int, **more) -> dict:
    return {"id": f"{mia()}/statuses/{number}",
            "type": "Note",
            "attributedTo": mia(),
            "published": day(number).isoformat(),
            "content": f"day {number}",
            "to": [public()],
            **more}


def create(number: int, **more) -> dict:
    return {"id": f"{mia()}/statuses/{number}/activity",
            "type": "Create",
            "actor": mia(),
            "published": day(number).isoformat(),
            "to": [public()],
            "cc": [f"{mia()}/followers"],
            "object": note(number),
            **more}


def boost(number: int, **more) -> dict:
    return create(number, **{"type": "Announce", "object": "https://elsewhere.example/notes/1", **more})


def documents(served: dict):
    async def document_at(url, **options):
        return served.get(url, ("not_found", {}, None))

    return patch.object(pages, "document_at", AsyncMock(side_effect=document_at))


def served(**more) -> dict:
    return {outbox(): ("succeeded",
                       {"type": "OrderedCollection", "totalItems": 60, "first": f"{outbox()}?page=1"},
                       None),
            f"{outbox()}?page=1": ("succeeded",
                                   {"orderedItems": [create(20), create(19)], "next": f"{outbox()}?page=2"},
                                   None),
            f"{outbox()}?page=2": ("succeeded",
                                   {"orderedItems": [create(18), create(12)], "next": f"{outbox()}?page=3"},
                                   None),
            f"{outbox()}?page=3": ("succeeded",
                                   {"orderedItems": [create(11), create(10)], "next": f"{outbox()}?page=4"},
                                   None),
            **more}


async def days_read(start: datetime) -> list[int]:
    return [post.published.day for post in (await fetch.posts_since(mia(), outbox(), start)).posts]


def test_a_post_is_known_by_its_object_and_dated_by_its_author():
    post = fetch.post_of(create(7), mia())

    assert post is not None
    assert (post.object_key, post.published) == (f"{mia()}/statuses/7", day(7))


def test_a_boost_is_known_by_its_activity():
    post = fetch.post_of(boost(7), mia())

    assert post is not None
    assert (post.object_key, post.published) == (f"{mia()}/statuses/7/activity", day(7))


def test_a_post_without_a_date_of_its_own_has_the_one_of_its_activity():
    post = fetch.post_of(create(7, object={**note(9), "published": None}), mia())

    assert post is not None
    assert post.published == day(7)


@pytest.mark.parametrize("entry", ["https://masto.example/users/mia/statuses/7/activity",
                                   None,
                                   create(7, type="Like"),
                                   create(7, type=None),
                                   create(7, id=None),
                                   create(7, actor="https://masto.example/users/sam"),
                                   create(7, id="https://evil.example/1"),
                                   create(7, object=note(7, id="https://evil.example/1")),
                                   create(7, object=None),
                                   create(7, published=None, object=note(7, published="yesterday")),
                                   create(7, to=["https://example.com/actors/alice"], cc=[], object=note(7, to=[]))])
def test_what_is_no_post_of_this_actor_for_everybody_is_left_out(entry):
    assert fetch.posts_of([entry, create(8)], mia()) == [fetch.post_of(create(8), mia())]


def test_a_post_for_followers_is_one_we_should_have_got():
    assert fetch.post_of(create(7, to=[f"{mia()}/followers"], cc=[], object=note(7, to=[])), mia()) is not None


async def test_an_outbox_is_read_back_to_where_the_silence_began(store):
    with documents(served()) as asked:
        assert await days_read(day(17)) == [20, 19, 18]

    assert [call.args[0] for call in asked.await_args_list] == [outbox(),
                                                                f"{outbox()}?page=1",
                                                                f"{outbox()}?page=2",
                                                                f"{outbox()}?page=3"]


async def test_a_page_with_nothing_new_is_the_last_one(store):
    with documents(served()) as asked:
        assert await days_read(day(20)) == []

    assert len(asked.await_args_list) == 2


async def test_posts_we_do_not_take_still_say_how_far_back_a_page_goes(store):
    likes = {"orderedItems": [create(3, type="Like"), create(2, type="Like")], "next": f"{outbox()}?page=2"}

    with documents(served(**{f"{outbox()}?page=1": ("succeeded", likes, None)})) as asked:
        assert await days_read(day(17)) == []

    assert len(asked.await_args_list) == 2


async def test_a_page_without_any_date_does_not_end_the_reading(store):
    strange = {"orderedItems": ["https://masto.example/1", {"type": "Create"}], "next": f"{outbox()}?page=2"}

    with documents(served(**{f"{outbox()}?page=1": ("succeeded", strange, None)})):
        assert await days_read(day(17)) == [18]


async def test_an_outbox_in_one_piece_is_read_too(store):
    whole = {"type": "OrderedCollection", "totalItems": 2, "orderedItems": [create(20), create(3)]}

    with documents({outbox(): ("succeeded", whole, None)}):
        assert await days_read(day(17)) == [20]


async def test_reading_ends_at_the_configured_number_of_pages(store):
    with documents(served()), patch.dict(cfg, {"max_pages": 2}):
        assert await days_read(day(1)) == [20, 19]


@pytest.mark.parametrize("state", ["not_found", "tombstone", "failed"])
async def test_an_outbox_that_cannot_be_read_says_why(store, state):
    with documents({outbox(): (state, {}, "120")}):
        assert await fetch.posts_since(mia(), outbox(), day(1)) == fetch.Reading(state, [], "120")


async def test_a_page_that_is_missing_in_the_middle_lets_the_round_try_again(store):
    with documents(served(**{f"{outbox()}?page=2": ("not_found", {}, "60")})):
        assert await fetch.posts_since(mia(), outbox(), day(1)) == fetch.Reading("failed", [], "60")


async def test_every_request_is_signed_and_has_a_limit(store):
    with documents(served()) as asked, patch.object(instance_key, "signer", lambda: "signature"):
        await days_read(day(17))

    assert all(call.kwargs == {"sign": "signature", "max_bytes": 4096} for call in asked.await_args_list)


def bare(**more) -> fetch.Post:
    post = fetch.post_of(create(7, object=note(7)["id"], **more), mia())
    assert post is not None

    return post


async def test_a_post_that_is_only_named_is_fetched(store):
    with documents({note(7)["id"]: ("succeeded", note(7), None)}):
        completed = await fetch.complete(bare(), mia())

    assert completed is not None
    assert completed.activity["object"]["content"] == "day 7"
    assert (completed.object_key, completed.published) == (note(7)["id"], day(7))


@pytest.mark.parametrize("answer", [("not_found", {}, None), ("succeeded", note(8), None), ("failed", note(7), None)])
async def test_a_post_that_cannot_be_fetched_is_left_out(store, answer):
    with documents({note(7)["id"]: answer}):
        assert await fetch.complete(bare(), mia()) is None


@pytest.mark.parametrize("entry", [create(7), boost(7)])
async def test_a_post_that_is_complete_and_a_boost_are_not_fetched_again(store, entry):
    post = fetch.post_of(entry, mia())
    assert post is not None

    with documents({}) as asked:
        assert await fetch.complete(post, mia()) == post

    assert asked.await_args_list == []


def test_a_page_is_older_when_its_newest_entry_is():
    assert fetch.older_than([create(3), create(9)], day(9))
    assert not fetch.older_than([create(3), create(9)], day(9) - timedelta(seconds=1))
    assert not fetch.older_than([], day(9))

