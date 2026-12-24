# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime, timezone
from unittest.mock import AsyncMock

import pytest

from profed.components.api.s2s.webfinger import projection
from profed.components.api.s2s.webfinger import storage as storage_module

from _fakes import FakeWebfingerStorage


@pytest.fixture(autouse=True)
def names(monkeypatch):
    fake = FakeWebfingerStorage()
    monkeypatch.setattr(storage_module, "storage", AsyncMock(return_value=fake))
    return fake


def actor(username, handle=None):
    return {"id": f"https://example.com/actors/{username}", "preferredUsername": handle or username}


def message(sequence_id, event_type, object_id, payload):
    return (sequence_id, event_type, object_id, datetime(2026, 12, 23, tzinfo=timezone.utc), payload)


async def followed(fake_bus, topic, *messages):
    fake_bus.topic(topic).messages = list(messages)
    projection.reset_last_seen(0)
    await projection.handle_user_events()


async def test_a_person_is_known_by_its_name(fake_bus, names):
    await followed(fake_bus, "person", message(1, "created", "bob", actor("bob")))

    assert names.names == {"bob": "bob"}


async def test_an_organization_is_known_by_its_handle(fake_bus, names):
    await followed(fake_bus, "organization_actors", message(1, "created", "4f2a_", actor("4f2a_", "amce_")))

    assert names.names == {"4f2a_": "amce_"}


async def test_the_latest_handle_counts(fake_bus, names):
    await followed(fake_bus,
                   "organization_actors",
                   message(1, "created", "4f2a_", actor("4f2a_", "amce_")),
                   message(2, "updated", "4f2a_", actor("4f2a_", "acme_")))

    assert names.names == {"4f2a_": "acme_"}


@pytest.mark.parametrize("topic, username", [("person", "bob"), ("organization_actors", "4f2a_")])
async def test_the_deleted_are_forgotten(fake_bus, names, topic, username):
    await followed(fake_bus,
                   topic,
                   message(1, "created", username, actor(username, "bob" if topic == "person" else "amce_")),
                   message(2, "deleted", username, {}))

    assert names.names == {}


@pytest.mark.parametrize("event_type, payload", [("unknown_event", {}), ("deleted", {"name": "Bob"}), ("updated", {})])
async def test_what_the_topic_does_not_allow_changes_nothing(fake_bus, names, event_type, payload):
    names.names["bob"] = "bob"

    await followed(fake_bus, "person", message(1, event_type, "bob", payload))

    assert names.names == {"bob": "bob"}


async def test_a_rebuild_reads_snapshots_and_events(fake_bus, names):
    fake_bus.topic("person").snapshots = [(10, [actor("alice"), {"preferredUsername": 42}, {"no_username": "carol"}])]
    fake_bus.topic("person").messages = [message(11, "created", "bob", actor("bob"))]
    fake_bus.topic("organization_actors").snapshots = [(10, [actor("4f2a_", "amce_")])]

    await projection.rebuild()

    assert names.names == {"alice": "alice", "bob": "bob", "4f2a_": "amce_"}


async def test_a_broken_storage_stops_the_rebuild(fake_bus, names):
    fake_bus.topic("person").snapshots = [(10, [actor("alice")])]
    names.named = AsyncMock(side_effect=RuntimeError("DB error"))

    with pytest.raises(RuntimeError, match="DB error"):
        await projection.rebuild()

