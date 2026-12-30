# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime, timedelta, timezone

import pytest

from profed.components.remote_outboxes import projections


def noon() -> datetime:
    return datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)


def mia() -> str:
    return "https://masto.example/users/mia"


def alice() -> str:
    return "https://example.com/actors/alice"


async def replayed(fake_bus, topic, rebuild, *events) -> None:
    fake_bus.topic(topic).messages = [(number, event_type, object_id, noon(), payload)
                                      for number, (event_type, object_id, payload) in enumerate(events, 1)]
    await rebuild()


async def followed(fake_bus, *events) -> None:
    await replayed(fake_bus,
                   "followers",
                   projections.rebuild_followers,
                   *((event_type, edge, {}) for event_type, edge in events))


async def test_somebody_who_is_followed_here_is_remembered_with_the_time_it_began(fake_bus, store):
    await followed(fake_bus, ("requested", f"{alice()}|{mia()}"), ("accepted", f"{alice()}|{mia()}"))

    assert store.follows == {("alice", mia()): noon()}


async def test_a_follow_nobody_accepted_does_not_count(fake_bus, store):
    await followed(fake_bus, ("requested", f"{alice()}|{mia()}"))

    assert store.follows == {}


@pytest.mark.parametrize("edge", [f"{mia()}|{alice()}",
                                  f"{mia()}|https://other.example/users/sam",
                                  "https://example.com/actors/bob|https://example.com/actors/alice"])
async def test_only_follows_from_here_to_elsewhere_count(fake_bus, store, edge):
    await followed(fake_bus, ("accepted", edge))

    assert store.follows == {}


@pytest.mark.parametrize("end", ["deleted", "rejected"])
async def test_a_follow_can_end(fake_bus, store, end):
    await followed(fake_bus, ("accepted", f"{alice()}|{mia()}"), (end, f"{alice()}|{mia()}"))

    assert store.follows == {}


async def discovered(fake_bus, actor_url, actor_data) -> None:
    await replayed(fake_bus,
                   "remote_actors",
                   projections.rebuild_remote_actors,
                   ("discovered", actor_url, {"actor_url": actor_url, "actor_data": actor_data}))


async def test_the_outbox_comes_from_the_document_of_the_actor(fake_bus, store):
    await discovered(fake_bus, mia(), {"id": mia(), "outbox": f"{mia()}/outbox"})

    assert store.outboxes == {mia(): f"{mia()}/outbox"}


@pytest.mark.parametrize("actor_url, actor_data", [(mia(), {"id": mia()}),
                                                   (alice(), {"id": alice(), "outbox": f"{alice()}/outbox"})])
async def test_who_has_no_outbox_elsewhere_is_not_read(fake_bus, store, actor_url, actor_data):
    await discovered(fake_bus, actor_url, actor_data)

    assert store.outboxes == {}


async def arrived(fake_bus, event_type, object_id, activity, username="alice") -> None:
    await replayed(fake_bus,
                   "incoming_activities",
                   projections.rebuild_arrivals,
                   (event_type, object_id, {"username": username, "activity": activity}))


@pytest.mark.parametrize("event_type, activity, key",
                         [("Create", {"actor": mia(), "object": {"id": "https://n/1", "type": "Note"}}, "https://n/1"),
                          ("Create", {"actor": mia(), "object": "https://n/1"}, "https://n/1"),
                          ("Announce", {"actor": mia(), "object": "https://n/1"}, "https://a/1"),
                          ("Update", {"actor": mia(), "object": {"id": "https://n/1", "type": "Note"}}, None),
                          ("Like", {"actor": mia(), "object": "https://n/1"}, None),
                          ("Accept", {"actor": mia(), "object": {"type": "Follow"}}, None)])
async def test_whatever_somebody_sends_shows_that_we_hear_them(fake_bus, store, event_type, activity, key):
    await arrived(fake_bus, event_type, "https://a/1", activity)

    [(actor_url, username, object_key, arrived_at, min_wait, _)] = store.arrivals
    assert (actor_url, username, object_key, arrived_at, min_wait) == (mia(), "alice", key, noon(), timedelta(days=1))


async def test_what_arrived_is_kept_a_little_longer_than_we_look_back(fake_bus, store):
    before = datetime.now(timezone.utc)
    await arrived(fake_bus, "Create", "https://a/1", {"actor": mia(), "object": "https://n/1"})

    assert before <= store.arrivals[0][5] + timedelta(days=31) <= datetime.now(timezone.utc)


@pytest.mark.parametrize("username, actor", [("", mia()), ("alice", alice()), ("alice", None)])
async def test_what_we_fetched_ourselves_and_what_comes_from_here_is_no_sign_of_life(fake_bus, store, username, actor):
    await arrived(fake_bus, "Create", "https://a/1", {"actor": actor, "object": "https://n/1"}, username)

    assert store.arrivals == []


@pytest.mark.parametrize("topic, rebuild, handle",
                         [("person", projections.rebuild_people, "alice"),
                          ("organization_actors", projections.rebuild_organizations, "acme_")])
async def test_the_profiles_of_people_and_organizations_are_kept_as_they_are_now(fake_bus,
                                                                                 store,
                                                                                 topic,
                                                                                 rebuild,
                                                                                 handle):
    await replayed(fake_bus,
                   topic,
                   rebuild,
                   ("created", "one", {"preferredUsername": handle, "name": "Before"}),
                   ("updated", "one", {"preferredUsername": handle, "name": "After"}),
                   ("created", "two", {"preferredUsername": handle, "name": "Gone"}),
                   ("deleted", "two", {}))

    assert {username: document["name"] for username, document in store.profiles.items()} == {"one": "After"}

