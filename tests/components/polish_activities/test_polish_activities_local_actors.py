# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch

import pytest

from profed import identity
from profed.components.polish_activities import local_actors
from profed.components.polish_activities import storage as storage_module


class FakeStorage:
    def __init__(self):
        self.remembered = []
        self.forgotten = []

    async def remember_actor(self, acct, actor_url):
        self.remembered.append((acct, actor_url))

    async def forget_actor(self, actor_url):
        self.forgotten.append(actor_url)


@pytest.fixture(autouse=True)
def store(monkeypatch):
    fake = FakeStorage()
    monkeypatch.setattr(storage_module, "storage", AsyncMock(return_value=fake))
    with patch.object(identity, "domain", lambda: "local.test"):
        yield fake


def message(sequence_id, event_type, name, payload):
    return (sequence_id, event_type, name, datetime(2026, 12, 19, tzinfo=timezone.utc), payload)


async def test_a_created_person_becomes_known(store):
    await local_actors.changed("alice", {"id": "https://local.test/actors/alice", "preferredUsername": "alice"})

    assert store.remembered == [("alice@local.test", "https://local.test/actors/alice")]


async def test_an_updated_person_is_remembered_again(store):
    await local_actors.changed("alice", {"id": "https://local.test/actors/alice2", "preferredUsername": "alice"})

    assert store.remembered[0][1] == "https://local.test/actors/alice2"


async def test_a_deleted_person_is_forgotten(store):
    await local_actors.deleted("alice", {})

    assert store.forgotten == ["https://local.test/actors/alice"]


async def test_persons_and_organizations_are_both_known(store, fake_bus):
    fake_bus.topic("person").messages = [message(1, "created", "alice", {"id": "https://local.test/actors/alice",
                                                                         "preferredUsername": "alice"})]
    fake_bus.topic("organization_actors").messages = [message(1, "created", "4f2a_", {
        "id": "https://local.test/actors/4f2a_",
        "preferredUsername": "amce_"})]

    await local_actors.handle_events()

    assert sorted(store.remembered) == [("alice@local.test", "https://local.test/actors/alice"),
                                        ("amce_@local.test", "https://local.test/actors/4f2a_")]

