# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime, timezone
from unittest.mock import AsyncMock

import pytest

from _fakes import configured
from profed.components.person_account import translator
import profed.components.person_account.storage as storage_module


TS = datetime(2026, 1, 1, tzinfo=timezone.utc)
ALICE_ACCT = "alice@example.com"
ALICE_ACTOR = "https://example.com/actors/alice"


@pytest.fixture
def cfg():
    with configured({"api": {"domain": "example.com"}, "profed": {"run": "person_account"}}):
        yield


class _FakeStore:
    def __init__(self):
        self.edges = set()
        self.statuses = set()

    async def add_edge(self, follower, following):
        if (follower, following) in self.edges:
            return False
        self.edges.add((follower, following))
        return True

    async def remove_edge(self, follower, following):
        if (follower, following) not in self.edges:
            return False
        self.edges.discard((follower, following))
        return True

    async def count_followers(self, acct):
        return sum(1 for follower, following in self.edges if following == acct)

    async def count_following(self, acct):
        return sum(1 for follower, following in self.edges if follower == acct)

    async def count_follows(self, acct):
        return (await self.count_followers(acct), await self.count_following(acct))

    async def add_status(self, username, status_id):
        if (username, status_id) in self.statuses:
            return False
        self.statuses.add((username, status_id))
        return True

    async def remove_status(self, username, status_id):
        if (username, status_id) not in self.statuses:
            return False
        self.statuses.discard((username, status_id))
        return True

    async def count_statuses(self, username):
        return sum(1 for u, _ in self.statuses if u == username)


@pytest.fixture
def fake_store(monkeypatch):
    store = _FakeStore()
    monkeypatch.setattr(storage_module, "storage", AsyncMock(return_value=store))
    return store


def _actor(username="alice"):
    base = f"https://example.com/actors/{username}"
    return {"@context": "https://www.w3.org/ns/activitystreams",
            "id": base,
            "type": "Person",
            "preferredUsername": username,
            "name": "Alice",
            "summary": "hi",
            "inbox": f"{base}/inbox",
            "outbox": f"{base}/outbox"}


def _msg(seq, event_type, object_id, payload, ts=TS):
    return (seq, event_type, object_id, ts, payload)


def _accounts(fake_bus):
    return fake_bus.topic("accounts").published


def _follower_edge(name):
    return f"https://remote.example/actors/{name}|{ALICE_ACTOR}"


def _following_edge(name):
    return f"{ALICE_ACTOR}|https://remote.example/actors/{name}"


def _local_follow_edge(name):
    return f"{ALICE_ACTOR}|https://example.com/actors/{name}"


def _status_create(note_id="https://example.com/notes/1"):
    return {"username": "alice", "activity": {"actor": ALICE_ACTOR, "object": {"id": note_id, "type": "Note"}}}


def _status_announce(boosted="https://remote.example/notes/9"):
    return {"username": "alice", "activity": {"actor": ALICE_ACTOR, "object": boosted}}


def _status_delete(note_id="https://example.com/notes/1"):
    return {"username": "alice", "activity": {"actor": ALICE_ACTOR, "object": note_id}}


def _actor_create():
    return {"username": "alice", "activity": {"actor": ALICE_ACTOR, "object": {"id": ALICE_ACTOR, "type": "Person"}}}


def _actor_self_delete():
    return {"username": "alice", "activity": {"actor": ALICE_ACTOR, "object": ALICE_ACTOR}}


@pytest.mark.asyncio
async def test_person_created_emits_account(fake_bus, fake_store, cfg):
    fake_bus.topic("person").messages = [_msg(1, "created", "alice", _actor())]

    await translator.handle_person_events()

    published = _accounts(fake_bus)
    assert len(published) == 1
    assert published[0]["event_type"] == "created"
    assert published[0]["object_id"] == "alice"
    acc = published[0]["payload"]
    assert acc["username"] == "alice"
    assert acc["acct"] == ALICE_ACCT
    assert acc["display_name"] == "Alice"
    assert acc["url"] == ALICE_ACTOR
    assert acc["followers_count"] == 0
    assert acc["following_count"] == 0
    assert acc["statuses_count"] == 0


@pytest.mark.asyncio
async def test_created_reflects_existing_follower_edges(fake_bus, fake_store, cfg):
    await fake_store.add_edge("https://remote.example/actors/bob", ALICE_ACTOR)
    await fake_store.add_edge("https://remote.example/actors/carol", ALICE_ACTOR)
    fake_bus.topic("person").messages = [_msg(5, "created", "alice", _actor())]

    await translator.handle_person_events()

    assert _accounts(fake_bus)[0]["payload"]["followers_count"] == 2


@pytest.mark.asyncio
async def test_created_reflects_existing_following_edges(fake_bus, fake_store, cfg):
    await fake_store.add_edge(ALICE_ACTOR, "https://remote.example/actors/bob")
    await fake_store.add_edge(ALICE_ACTOR, "https://remote.example/actors/carol")
    fake_bus.topic("person").messages = [_msg(5, "created", "alice", _actor())]

    await translator.handle_person_events()

    assert _accounts(fake_bus)[0]["payload"]["following_count"] == 2


@pytest.mark.asyncio
async def test_created_at_from_published(fake_bus, fake_store, cfg):
    actor = {**_actor(), "published": "2026-01-01T00:00:00+00:00"}
    fake_bus.topic("person").messages = [_msg(1, "created", "alice", actor)]

    await translator.handle_person_events()

    assert _accounts(fake_bus)[0]["payload"]["created_at"] == "2026-01-01T00:00:00+00:00"


@pytest.mark.asyncio
async def test_person_updated_emits_updated_account(fake_bus, fake_store, cfg):
    fake_bus.topic("person").messages = [_msg(1, "updated", "alice", _actor())]

    await translator.handle_person_events()

    published = _accounts(fake_bus)
    assert [p["event_type"] for p in published] == ["updated"]
    assert published[0]["payload"]["username"] == "alice"


@pytest.mark.asyncio
async def test_person_deleted_emits_deleted(fake_bus, fake_store, cfg):
    fake_bus.topic("person").messages = [_msg(1, "deleted", "alice", {})]

    await translator.handle_person_events()

    published = _accounts(fake_bus)
    assert [p["event_type"] for p in published] == ["deleted"]
    assert published[0]["payload"] == {}


@pytest.mark.asyncio
async def test_accepted_follower_emits_followers_changed(fake_bus, fake_store, cfg):
    fake_bus.topic("followers").messages = [_msg(1, "accepted", _follower_edge("bob"), {})]

    await translator.handle_followers_events()

    published = _accounts(fake_bus)
    assert len(published) == 1
    assert published[0]["event_type"] == "followers_changed"
    assert published[0]["object_id"] == "alice"
    assert published[0]["payload"]["count"] == 1


@pytest.mark.asyncio
async def test_followers_changed_tracks_count(fake_bus, fake_store, cfg):
    fake_bus.topic("followers").messages = [
        _msg(1, "accepted", _follower_edge("bob"), {}),
        _msg(2, "accepted", _follower_edge("carol"), {}),
        _msg(3, "deleted", _follower_edge("bob"), {})]

    await translator.handle_followers_events()

    published = _accounts(fake_bus)
    assert all(p["event_type"] == "followers_changed" for p in published)
    assert all(p["object_id"] == "alice" for p in published)
    assert [p["payload"]["count"] for p in published] == [1, 2, 1]


@pytest.mark.asyncio
async def test_deleting_unknown_edge_emits_nothing(fake_bus, fake_store, cfg):
    fake_bus.topic("followers").messages = [_msg(1, "deleted", _follower_edge("dan"), {})]

    await translator.handle_followers_events()

    assert _accounts(fake_bus) == []


@pytest.mark.asyncio
async def test_requested_is_ignored(fake_bus, fake_store, cfg):
    fake_bus.topic("followers").messages = [_msg(1, "requested", _follower_edge("bob"), {})]

    await translator.handle_followers_events()

    assert _accounts(fake_bus) == []


@pytest.mark.asyncio
async def test_rejected_is_ignored(fake_bus, fake_store, cfg):
    fake_bus.topic("followers").messages = [_msg(1, "rejected", _following_edge("bob"), {})]

    await translator.handle_followers_events()

    assert _accounts(fake_bus) == []


@pytest.mark.asyncio
async def test_duplicate_accept_emits_once(fake_bus, fake_store, cfg):
    fake_bus.topic("followers").messages = [_msg(1, "accepted", _follower_edge("bob"), {}),
                                            _msg(2, "accepted", _follower_edge("bob"), {})]

    await translator.handle_followers_events()

    assert [p["payload"]["count"] for p in _accounts(fake_bus)] == [1]


@pytest.mark.asyncio
async def test_outgoing_accept_emits_following_changed(fake_bus, fake_store, cfg):
    fake_bus.topic("followers").messages = [_msg(1, "accepted", _following_edge("bob"), {})]

    await translator.handle_followers_events()

    published = _accounts(fake_bus)
    assert len(published) == 1
    assert published[0]["event_type"] == "following_changed"
    assert published[0]["object_id"] == "alice"
    assert published[0]["payload"]["count"] == 1


@pytest.mark.asyncio
async def test_local_follow_emits_both_sides(fake_bus, fake_store, cfg):
    fake_bus.topic("followers").messages = [_msg(1, "accepted", _local_follow_edge("bob"), {})]

    await translator.handle_followers_events()

    published = _accounts(fake_bus)
    emitted = {(p["event_type"], p["object_id"]) for p in published}
    assert emitted == {("followers_changed", "bob"), ("following_changed", "alice")}
    assert all(p["payload"]["count"] == 1 for p in published)


@pytest.mark.asyncio
async def test_status_create_increments(fake_bus, fake_store, cfg):
    fake_bus.topic("activities").messages = [_msg(1, "Create", "n1", _status_create("n1"))]

    await translator.handle_statuses_events()

    assert _accounts(fake_bus)[0]["payload"]["count"] == 1


@pytest.mark.asyncio
async def test_status_announce_increments(fake_bus, fake_store, cfg):
    fake_bus.topic("activities").messages = [_msg(1, "Announce", "b1", _status_announce())]

    await translator.handle_statuses_events()

    assert _accounts(fake_bus)[0]["payload"]["count"] == 1


@pytest.mark.asyncio
async def test_status_delete_decrements(fake_bus, fake_store, cfg):
    await fake_store.add_status("alice", "n1")
    await fake_store.add_status("alice", "n2")
    fake_bus.topic("activities").messages = [_msg(1, "Delete", "n1", _status_delete("n1"))]

    await translator.handle_statuses_events()

    assert _accounts(fake_bus)[0]["payload"]["count"] == 1


@pytest.mark.asyncio
async def test_statuses_skips_actor_create(fake_bus, fake_store, cfg):
    fake_bus.topic("activities").messages = [_msg(1, "Create", ALICE_ACTOR, _actor_create())]

    await translator.handle_statuses_events()

    assert _accounts(fake_bus) == []


@pytest.mark.asyncio
async def test_statuses_skips_actor_self_delete(fake_bus, fake_store, cfg):
    fake_bus.topic("activities").messages = [_msg(1, "Delete", ALICE_ACTOR, _actor_self_delete())]

    await translator.handle_statuses_events()

    assert _accounts(fake_bus) == []


@pytest.mark.asyncio
async def test_duplicate_status_create_counts_once(fake_bus, fake_store, cfg):
    fake_bus.topic("activities").messages = [_msg(1, "Create", "n1", _status_create("n1")),
                                             _msg(2, "Create", "n1", _status_create("n1"))]

    await translator.handle_statuses_events()

    assert [a["payload"]["count"] for a in _accounts(fake_bus)] == [1]


@pytest.mark.asyncio
async def test_deleting_unknown_status_emits_nothing(fake_bus, fake_store, cfg):
    fake_bus.topic("activities").messages = [_msg(1, "Delete", "n1", _status_delete("n1"))]

    await translator.handle_statuses_events()

    assert _accounts(fake_bus) == []


async def test_following_an_organization_counts_only_the_person(fake_bus, fake_store, cfg):
    fake_bus.topic("followers").messages = [_msg(1, "accepted", _local_follow_edge("amce_"), {})]

    await translator.handle_followers_events()

    assert [(p["event_type"], p["object_id"]) for p in _accounts(fake_bus)] == [("following_changed", "alice")]


async def test_the_statuses_of_an_organization_are_counted_elsewhere(fake_bus, fake_store, cfg):
    fake_bus.topic("activities").messages = [_msg(1, "Create", "n1", {"username": "amce_",
                                                                      "activity": {"object": {"id": "n1",
                                                                                              "type": "Note"}}})]

    await translator.handle_statuses_events()

    assert _accounts(fake_bus) == []

