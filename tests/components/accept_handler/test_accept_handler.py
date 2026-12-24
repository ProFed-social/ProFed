# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock

import pytest

from profed.components import accept_handler
from profed.components.accept_handler import projections
from profed.components.accept_handler import storage as storage_module
from profed.core.message_bus.source_key import source_key

from _fakes import configured


class FakeAcceptStorage:
    def __init__(self):
        self.requests = {}
        self.accepts = {}

    async def requested(self, follower, following, requested_at):
        self.requests[(follower, following)] = requested_at

    async def closed(self, follower, following):
        self.requests.pop((follower, following), None)

    async def accepted(self, follower, following, sequence_id, received_at):
        self.accepts[(follower, following)] = (sequence_id, received_at)

    async def answer(self, follower, following):
        sequence_id, received_at = self.accepts.get((follower, following), (None, None))
        requested_at = self.requests.get((follower, following))
        return sequence_id if received_at and requested_at and received_at >= requested_at else None


@pytest.fixture(autouse=True)
def instance():
    with configured({"profed": {"run": ""}, "web_server": {"domain": "profed.example"}}):
        yield


@pytest.fixture(autouse=True)
def store(monkeypatch):
    fake = FakeAcceptStorage()
    monkeypatch.setattr(storage_module, "storage", AsyncMock(return_value=fake))
    return fake


def alice():
    return "https://profed.example/actors/alice"


def bob():
    return "https://remote.example/actors/bob"


def at(minute):
    return datetime(2026, 12, 24, tzinfo=timezone.utc) + timedelta(minutes=minute)


def relation(minute, event_type, follower=None, following=None):
    return (minute, event_type, f"{follower or alice()}|{following or bob()}", at(minute), {})


def follow(**changes):
    return {"id": f"{alice()}#follows/1", "type": "Follow", "actor": alice(), "object": bob(), **changes}


def answer(minute, event_type="Accept", username="alice", **changes):
    return (minute,
            event_type,
            f"{bob()}#answers/{minute}",
            at(minute),
            {"username": username, "activity": {"actor": bob(), "object": follow(), **changes}})


async def replayed(fake_bus, relations=(), answers=()):
    fake_bus.topic("followers").messages = list(relations)
    fake_bus.topic("incoming_activities").messages = list(answers)
    await projections.rebuild_followers()
    await projections.rebuild_answers()


def published(fake_bus):
    return [(event["event_type"], event["object_id"]) for event in fake_bus.topic("followers").published]


async def test_an_accepted_request_becomes_a_follow(fake_bus):
    await replayed(fake_bus, [relation(1, "requested")], [answer(2)])

    [event] = fake_bus.topic("followers").published
    assert (event["event_type"], event["object_id"], event["payload"]) == ("accepted", f"{alice()}|{bob()}", {})
    assert source_key("incoming_activities").message_id(2) in fake_bus.topic("followers")._published_ids


async def test_an_actor_in_the_follow_may_be_an_object(fake_bus):
    await replayed(fake_bus, [relation(1, "requested")], [answer(2, object=follow(actor={"id": alice()}))])

    assert published(fake_bus) == [("accepted", f"{alice()}|{bob()}")]


@pytest.mark.parametrize("relations", [[],
                                       [relation(1, "requested", following="https://remote.example/actors/carol")],
                                       [relation(1, "requested", follower="https://profed.example/actors/dave")],
                                       [relation(1, "requested"), relation(2, "deleted")],
                                       [relation(1, "requested"), relation(2, "rejected")],
                                       [relation(1, "requested"), relation(2, "accepted")]])
async def test_an_accept_without_an_open_request_changes_nothing(fake_bus, relations):
    await replayed(fake_bus, relations, [answer(3)])

    assert published(fake_bus) == []


async def test_the_request_may_become_known_after_the_accept(fake_bus):
    await replayed(fake_bus, [], [answer(3)])

    await projections.requested(f"{alice()}|{bob()}", {}, at(2))

    assert published(fake_bus) == [("accepted", f"{alice()}|{bob()}")]


async def test_an_accept_does_not_count_for_a_later_request(fake_bus):
    await replayed(fake_bus, [], [answer(3)])

    await projections.requested(f"{alice()}|{bob()}", {}, at(4))

    assert published(fake_bus) == []


async def test_requests_from_elsewhere_are_not_kept(fake_bus, store):
    await replayed(fake_bus, [relation(1, "requested", follower=bob(), following=alice())])

    assert store.requests == {}


async def test_a_reject_ends_the_relation(fake_bus):
    await replayed(fake_bus, [relation(1, "requested")], [answer(2, "Reject")])

    [event] = fake_bus.topic("followers").published
    assert (event["event_type"], event["object_id"]) == ("rejected", f"{alice()}|{bob()}")
    assert source_key("incoming_activities").message_id(2) in fake_bus.topic("followers")._published_ids


@pytest.mark.parametrize("event_type", ["Accept", "Reject"])
@pytest.mark.parametrize("changes", [{"username": "carol"},
                                     {"object": follow(actor="https://profed.example/actors/carol")},
                                     {"object": f"{alice()}#follows/1"},
                                     {"object": None},
                                     {"actor": None}])
async def test_an_answer_to_something_else_is_ignored(fake_bus, event_type, changes):
    await replayed(fake_bus, [relation(1, "requested")], [answer(2, event_type, **changes)])

    assert published(fake_bus) == []


async def test_the_requests_are_known_before_the_answers(monkeypatch):
    order = []

    def noting(name):
        return AsyncMock(side_effect=lambda: order.append(name))

    batch = MagicMock(__aenter__=AsyncMock(), __aexit__=AsyncMock(return_value=False))
    monkeypatch.setattr(storage_module, "init", AsyncMock())
    monkeypatch.setattr(storage_module,
                        "storage",
                        AsyncMock(return_value=MagicMock(ensure_schema=noting("schema"),
                                                         batched=MagicMock(return_value=batch))))
    names = ["rebuild_followers", "rebuild_answers", "handle_followers", "handle_answers"]
    for name in names:
        monkeypatch.setattr(accept_handler, name, noting(name))

    await accept_handler.AcceptHandler({}, lambda: order.append("ready"))

    assert order == ["schema", *names[:2], "ready", *names[2:]]

