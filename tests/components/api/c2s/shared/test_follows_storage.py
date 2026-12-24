# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from unittest.mock import AsyncMock

import pytest

from profed.components.api.c2s.shared.follows.storage import _Storage


def alice() -> str:
    return "https://example.com/actors/alice"


def bob() -> str:
    return "https://remote.example/users/bob"


def edge(follower: str, follower_id: int, following: str, following_id: int, state: str) -> dict:
    return {"follower": follower,
            "follower_id": follower_id,
            "following": following,
            "following_id": following_id,
            "state": state}


def store_with(**answers) -> _Storage:
    store = _Storage(None)
    for name, answer in answers.items():
        setattr(store, name, AsyncMock(return_value=answer))
    return store


def said(call) -> tuple[str, tuple]:
    return " ".join(call.await_args.args[0].split()), call.await_args.args[1:]


async def test_relationships_maps_following_requested_followed_by():
    store = store_with(fetch_all=[edge(alice(), 1, bob(), 11, "accepted"),
                                  edge(alice(), 1, "https://remote.example/users/carol", 22, "requested"),
                                  edge("https://remote.example/users/dan", 33, alice(), 1, "accepted")])

    assert await store.relationships(alice(), [11, 22, 33]) == {
        11: {"following": True, "requested": False, "followed_by": False},
        22: {"following": False, "requested": True, "followed_by": False},
        33: {"following": False, "requested": False, "followed_by": True}}


async def test_both_directions_are_told_apart():
    store = store_with(fetch_all=[edge(alice(), 1, bob(), 11, "requested"), edge(bob(), 11, alice(), 1, "accepted")])

    assert await store.relationships(alice(), [11]) == {
        11: {"following": False, "requested": True, "followed_by": True}}


async def test_nobody_follows_oneself_because_others_do():
    store = store_with(fetch_all=[edge(bob(), 11, alice(), 1, "accepted")])

    assert (await store.relationships(alice(), [1, 11]))[1] == {
        "following": False, "requested": False, "followed_by": False}


async def test_a_request_from_somebody_is_no_relationship():
    store = store_with(fetch_all=[edge(bob(), 11, alice(), 1, "requested")])

    assert await store.relationships(alice(), [11]) == {
        11: {"following": False, "requested": False, "followed_by": False}}


async def test_relationships_defaults_unknown_target_to_false():
    assert await store_with(fetch_all=[]).relationships(alice(), [99]) == {
        99: {"following": False, "requested": False, "followed_by": False}}


async def test_relationships_are_read_by_the_address_of_the_viewer():
    store = store_with(fetch_all=[])

    await store.relationships(alice(), [99])

    sql, values = said(store.fetch_all)
    assert ("WHERE (f.follower = $1 AND following.account_id = ANY($2)) OR "
            "(f.following = $1 AND follower.account_id = ANY($2))") in sql
    assert values == (alice(), [99])


async def test_the_followers_are_read_by_and_named_by_address():
    store = store_with(fetch_all=[{"follower": bob()}])

    assert await store.get_followers(alice()) == [bob()]
    sql, values = said(store.fetch_all)
    assert sql.startswith("SELECT f.follower FROM") and sql.endswith("WHERE f.following = $1 AND f.state = 'accepted'")
    assert values == (alice(),)


async def test_the_followed_are_read_by_and_named_by_address():
    store = store_with(fetch_all=[{"following": bob()}])

    assert await store.get_following(alice()) == [bob()]
    sql, values = said(store.fetch_all)
    assert sql.startswith("SELECT f.following FROM") and sql.endswith("WHERE f.follower = $1 AND f.state = 'accepted'")
    assert values == (alice(),)


@pytest.mark.parametrize("name, side", [("count_followers", "following"), ("count_following", "follower")])
async def test_follows_are_counted_by_address(name, side):
    store = store_with(fetch_one={"n": 3})

    assert await getattr(store, name)(alice()) == 3
    sql, values = said(store.fetch_one)
    assert sql.startswith("SELECT COUNT(*) AS n") and sql.endswith(f"WHERE f.{side} = $1 AND f.state = 'accepted'")
    assert values == (alice(),)


@pytest.mark.parametrize("name", ["count_followers", "count_following"])
async def test_nothing_counted_is_zero(name):
    assert await getattr(store_with(fetch_one=None), name)(alice()) == 0


async def test_the_requests_are_read_by_the_address_of_the_requested():
    store = store_with(fetch_all=[{"follower": "bob@remote.example", "follower_id": 11, "follow_activity_id": None}])

    assert [row["follower"] for row in await store.follow_requests(alice())] == ["bob@remote.example"]
    sql, values = said(store.fetch_all)
    assert "WHERE f.following = $1 AND f.state = 'requested'" in sql
    assert values == (alice(),)


async def test_a_single_edge_is_read_by_both_addresses():
    found = {"follower": alice(), "following": bob(), "state": "accepted", "follow_activity_id": f"{alice()}#follows/x"}
    store = store_with(fetch_one=found)

    assert await store.get(alice(), bob()) == found
    assert said(store.fetch_one) == ("SELECT follower, following, state, follow_activity_id FROM api.follows "
                                     "WHERE follower = $1 AND following = $2",
                                     (alice(), bob()))


async def test_a_missing_edge_is_none():
    assert await store_with(fetch_one=None).get(alice(), bob()) is None

