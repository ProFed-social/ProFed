# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import re
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock

import pytest

from profed.components.organization_actor import storage as storage_module
from profed.components.organization_actor import translator
from profed.core.message_bus.source_key import source_key
from profed.topics.organization_actors_topic import validate_organization_actors_event

from _fakes import configured


class FakeActorStore:
    def __init__(self):
        self.rows = {}

    async def ensure_schema(self):
        return None

    async def founded(self, organization):
        self.rows.setdefault(organization["id"], dict(organization))

    async def edited(self, organization, changes):
        row = self.rows.get(organization)
        if row is not None:
            row["profile"] = {**row["profile"], **changes}
        return row

    async def deleted(self, organization):
        return self.rows.pop(organization, None)


@pytest.fixture(autouse=True)
def instance():
    with configured({"profed": {"run": ""}, "web_server": {"domain": "profed.example"}}):
        yield


@pytest.fixture
def store(monkeypatch):
    fake = FakeActorStore()
    monkeypatch.setattr(storage_module, "storage", AsyncMock(return_value=fake))
    return fake


def at() -> datetime:
    return datetime(2026, 12, 19, 10, 0, tzinfo=timezone.utc)


def message(sequence_id, event_type, payload, organization="o1"):
    return (sequence_id, event_type, organization, at(), payload)


def founded(handle="amce_", **more):
    return {"by": "alice",
            "handle": handle,
            "owner": {"user": "alice"},
            "public_key_pem": "PUBLIC KEY",
            "private_key_pem": "PRIVATE KEY",
            **more}


def published(fake_bus):
    return fake_bus.topic("organization_actors").published


async def replayed(fake_bus, *messages):
    fake_bus.topic("organizations").messages = list(messages)
    await translator.rebuild()


async def test_a_founding_describes_the_organization(fake_bus, store):
    await replayed(fake_bus, message(1, "founded", founded(name="AMCE Solutions")))

    [event] = published(fake_bus)
    assert (event["event_type"], event["object_id"]) == ("created", "amce_")
    assert {key: event["payload"][key] for key in ("id", "type", "name", "published")} == {
        "id": "https://profed.example/actors/amce_",
        "type": "Organization",
        "name": "AMCE Solutions",
        "published": "2026-12-19T10:00:00+00:00"}
    assert event["payload"]["publicKey"]["publicKeyPem"] == "PUBLIC KEY"
    assert "PRIVATE KEY" not in str(event["payload"])
    assert validate_organization_actors_event("created", event["payload"]) == event["payload"]


async def test_the_description_keeps_the_place_in_the_organizations(fake_bus, store):
    await replayed(fake_bus, message(7, "founded", founded()))

    assert source_key("organizations").message_id(7) in fake_bus.topic("organization_actors")._published_ids


async def test_an_edit_describes_the_whole_organization_again(fake_bus, store):
    await replayed(fake_bus,
                   message(1, "founded", founded(name="AMCE Solutions")),
                   message(2, "profile_edited", {"by": "alice", "profile": {"slogan": "We make things"}}))

    [_, event] = published(fake_bus)
    assert (event["event_type"], event["object_id"]) == ("updated", "amce_")
    assert (event["payload"]["name"], event["payload"]["slogan"]) == ("AMCE Solutions", "We make things")


async def test_a_cleared_field_disappears(fake_bus, store):
    await replayed(fake_bus,
                   message(1, "founded", founded(name="AMCE Solutions")),
                   message(2, "profile_edited", {"by": "alice", "profile": {"slogan": "We make things"}}),
                   message(3, "profile_edited", {"by": "alice", "profile": {"slogan": None}}))

    assert "slogan" not in published(fake_bus)[-1]["payload"]


async def test_an_edit_of_an_unknown_organization_says_nothing(fake_bus, store):
    await replayed(fake_bus, message(2, "profile_edited", {"by": "alice", "profile": {"slogan": "Lost"}}))

    assert published(fake_bus) == []


async def test_a_deletion_removes_the_description(fake_bus, store):
    await replayed(fake_bus, message(1, "founded", founded("press.amce_")), message(2, "deleted", {"by": "alice"}))

    assert [(event["event_type"], event["object_id"], event["payload"]) for event in published(fake_bus)][1] == (
        "deleted", "press.amce_", {})
    assert store.rows == {}


async def test_a_deletion_of_an_unknown_organization_says_nothing(fake_bus, store):
    await replayed(fake_bus, message(2, "deleted", {"by": "alice"}))

    assert published(fake_bus) == []


@pytest.mark.parametrize("verb, payload", [("role_granted", {"by": "alice", "user": "bob", "role": "member"}),
                                           ("transfer_offered", {"by": "alice", "offer": "f1", "to": {"user": "bob"}}),
                                           ("admin_configured", {"admin": "root"})])
async def test_what_does_not_change_the_description_says_nothing(fake_bus, store, verb, payload):
    await replayed(fake_bus, message(1, "founded", founded()), message(2, verb, payload))

    assert len(published(fake_bus)) == 1


async def test_replaying_describes_nothing_twice(fake_bus, store):
    messages = [message(1, "founded", founded()),
                message(2, "profile_edited", {"by": "alice", "profile": {"slogan": "Hi"}})]

    await replayed(fake_bus, *messages)
    store.rows.clear()
    await replayed(fake_bus, *messages)

    assert [event["event_type"] for event in published(fake_bus)] == ["created", "updated"]


@pytest.fixture
def conn():
    connection = MagicMock()
    connection.execute = AsyncMock()
    connection.fetchrow = AsyncMock(return_value=None)
    return connection


@pytest.fixture
async def real_store(conn, monkeypatch):
    pool = MagicMock()
    pool.acquire = MagicMock(return_value=MagicMock(__aenter__=AsyncMock(return_value=conn),
                                                    __aexit__=AsyncMock(return_value=False)))
    monkeypatch.setattr(storage_module, "init_pool", AsyncMock(return_value=pool))
    await storage_module.init({})
    return await storage_module.storage()


def flat(sql):
    return re.sub(r"\s+", " ", sql).strip()


async def test_the_table_lives_in_the_components_schema(real_store, conn):
    await real_store.ensure_schema()

    assert "UNLOGGED TABLE IF NOT EXISTS organization_actor.organizations" in flat(conn.execute.await_args.args[0])


async def test_a_founding_is_stored_once(real_store, conn):
    await real_store.founded({"id": "o1",
                              "handle": "amce_",
                              "profile": {},
                              "public_key_pem": "PUBLIC KEY",
                              "published": "2026"})

    assert "ON CONFLICT (id) DO NOTHING" in flat(conn.execute.await_args.args[0])
    assert conn.execute.await_args.args[1:] == ("o1", "amce_", {}, "PUBLIC KEY", "2026")


async def test_an_edit_merges_and_answers_with_the_organization(real_store, conn):
    conn.fetchrow.return_value = {"id": "o1"}

    assert await real_store.edited("o1", {"slogan": None}) == {"id": "o1"}
    assert "SET profile = profile || $2::jsonb WHERE id = $1 RETURNING id, handle" in flat(
        conn.fetchrow.await_args.args[0])


async def test_a_deletion_answers_with_the_handle(real_store, conn):
    conn.fetchrow.return_value = {"handle": "amce_"}

    assert await real_store.deleted("o1") == {"handle": "amce_"}
    assert "RETURNING handle" in flat(conn.fetchrow.await_args.args[0])


async def test_an_uninitialised_storage_says_so(monkeypatch):
    init, storage = storage_module.held()

    with pytest.raises(RuntimeError, match="organization_actor"):
        await storage()

