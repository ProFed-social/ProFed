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

    async def scaled(self, organization, media_id, variants):
        row = self.rows.get(organization)
        if row is None or (row["profile"].get("avatar") or {}).get("media_id") != media_id:
            return None
        row["profile"] = {**row["profile"], "avatar": {"media_id": media_id, "variants": variants}}
        return row

    async def deleted(self, organization):
        return self.rows.pop(organization, None)

    async def organization(self, organization):
        return self.rows.get(organization)

    async def relatives(self, organization):
        parent = (self.rows.get(organization) or {}).get("parent")
        return {"parent": self.rows[parent]["handle"] if parent in self.rows else None,
                "children": sorted(row["handle"] for row in self.rows.values() if row.get("parent") == organization)}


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


def suborganization(handle="press.amce_", parent="o1"):
    return founded(handle, owner={"organization": parent})


def relatives_of(event):
    return (event["payload"].get("parentOrganization"), event["payload"].get("subOrganization"))


def actor(handle):
    return {"type": "Organization", "id": f"https://profed.example/actors/{handle}"}


async def test_a_suborganization_names_its_parent_and_the_parent_its_new_child(fake_bus, store):
    await replayed(fake_bus,
                   message(1, "founded", founded(name="AMCE Solutions")),
                   message(2, "founded", suborganization(), "o2"))

    [_, child, parent] = published(fake_bus)
    assert ((child["event_type"], child["object_id"], relatives_of(child)) ==
            ("created", "press.amce_", (actor("amce_"), None)))
    assert ((parent["event_type"], parent["object_id"], relatives_of(parent)) ==
            ("updated", "amce_", (None, [actor("press.amce_")])))
    assert parent["payload"]["name"] == "AMCE Solutions"


async def test_the_update_of_the_parent_has_its_own_place_in_the_organizations(fake_bus, store):
    await replayed(fake_bus, message(1, "founded", founded()), message(5, "founded", suborganization(), "o2"))

    assert {source_key("organizations").message_id(5), source_key("organizations|parent").message_id(5)} <= set(
        fake_bus.topic("organization_actors")._published_ids)


async def test_a_parent_names_only_its_direct_children(fake_bus, store):
    await replayed(fake_bus,
                   message(1, "founded", founded()),
                   message(2, "founded", suborganization("press.amce_"), "o2"),
                   message(3, "founded", suborganization("dev.amce_"), "o3"),
                   message(4, "founded", suborganization("web.press.amce_", "o2"), "o4"))

    parents = [event for event in published(fake_bus) if event["event_type"] == "updated"]
    assert [(event["object_id"], relatives_of(event)) for event in parents][-2:] == [
        ("amce_", (None, [actor("dev.amce_"), actor("press.amce_")])),
        ("press.amce_", (actor("amce_"), [actor("web.press.amce_")]))]


async def test_an_edit_keeps_the_relatives(fake_bus, store):
    await replayed(fake_bus,
                   message(1, "founded", founded()),
                   message(2, "founded", suborganization(), "o2"),
                   message(3, "profile_edited", {"by": "alice", "profile": {"slogan": "Hi"}}, "o2"))

    assert relatives_of(published(fake_bus)[-1]) == (actor("amce_"), None)


async def test_a_deleted_child_leaves_its_parent(fake_bus, store):
    await replayed(fake_bus,
                   message(1, "founded", founded()),
                   message(2, "founded", suborganization(), "o2"),
                   message(3, "deleted", {"by": "alice"}, "o2"))

    [deleted, parent] = published(fake_bus)[-2:]
    assert (deleted["event_type"], deleted["object_id"]) == ("deleted", "press.amce_")
    assert (parent["event_type"], parent["object_id"], relatives_of(parent)) == ("updated", "amce_", (None, None))
    assert source_key("organizations|parent").message_id(3) in fake_bus.topic("organization_actors")._published_ids


async def test_a_root_has_no_parent_to_tell(fake_bus, store):
    await replayed(fake_bus, message(1, "founded", founded()), message(2, "deleted", {"by": "alice"}))

    assert [event["event_type"] for event in published(fake_bus)] == ["created", "deleted"]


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
    assert conn.execute.await_args.args[1:] == ("o1", "amce_", {}, "PUBLIC KEY", "2026", None)


async def test_a_founding_keeps_the_parent(real_store, conn):
    await real_store.founded({"id": "o2",
                              "handle": "press.amce_",
                              "profile": {},
                              "public_key_pem": "PUBLIC KEY",
                              "published": "2026",
                              "parent": "o1"})

    assert "(id, handle, profile, public_key_pem, published, parent)" in flat(conn.execute.await_args.args[0])
    assert conn.execute.await_args.args[-1] == "o1"


async def test_the_table_knows_the_parent(real_store, conn):
    await real_store.ensure_schema()

    assert "parent TEXT" in flat(conn.execute.await_args.args[0])


async def test_relatives_are_the_handles_of_parent_and_direct_children(real_store, conn):
    conn.fetchrow.return_value = {"parent": "amce_", "children": ["dev.press.amce_"]}

    assert await real_store.relatives("o2") == {"parent": "amce_", "children": ["dev.press.amce_"]}
    sql = flat(conn.fetchrow.await_args.args[0])
    assert "above.id = own.parent" in sql
    assert "below.parent = own.id ORDER BY below.handle" in sql
    assert conn.fetchrow.await_args.args[1:] == ("o2",)


async def test_an_unknown_organization_has_no_relatives(real_store, conn):
    assert await real_store.relatives("o9") == {"parent": None, "children": []}


async def test_an_organization_is_read_whole(real_store, conn):
    conn.fetchrow.return_value = {"id": "o1", "handle": "amce_"}

    assert await real_store.organization("o1") == {"id": "o1", "handle": "amce_"}
    assert flat(conn.fetchrow.await_args.args[0]) == ("SELECT id, handle, profile, public_key_pem, published "
                                                      "FROM organization_actor.organizations WHERE id = $1")


async def test_an_edit_merges_and_answers_with_the_organization(real_store, conn):
    conn.fetchrow.return_value = {"id": "o1"}

    assert await real_store.edited("o1", {"slogan": None}) == {"id": "o1"}
    assert "SET profile = profile || $2::jsonb WHERE id = $1 RETURNING id, handle" in flat(
        conn.fetchrow.await_args.args[0])


async def test_a_deletion_answers_with_handle_and_parent(real_store, conn):
    conn.fetchrow.return_value = {"handle": "press.amce_", "parent": "o1"}

    assert await real_store.deleted("o2") == {"handle": "press.amce_", "parent": "o1"}
    assert "RETURNING handle, parent" in flat(conn.fetchrow.await_args.args[0])


async def test_an_uninitialised_storage_says_so(monkeypatch):
    init, storage = storage_module.held()

    with pytest.raises(RuntimeError, match="organization_actor"):
        await storage()


def with_avatar(sequence_id, media_id):
    return message(sequence_id, "profile_edited", {"by": "alice", "profile": {"avatar": {"media_id": media_id}}})


def scaled(sequence_id, media_id):
    return message(sequence_id, "image_scaled", {"media_id": media_id, "variants": ["large", "small"]})


async def test_the_original_is_described_first_and_the_scaled_image_later(fake_bus, store, fake_media_storage):
    await replayed(fake_bus, message(1, "founded", founded()), with_avatar(2, "m1"), scaled(3, "m1"))

    assert [event["payload"]["icon"]["url"] for event in published(fake_bus)[1:]] == [
        "https://fake.example.com/m1", "https://fake.example.com/m1_large"]
    assert source_key("organizations").message_id(3) in fake_bus.topic("organization_actors")._published_ids


async def test_the_scaling_of_a_replaced_image_says_nothing(fake_bus, store, fake_media_storage):
    await replayed(fake_bus,
                   message(1, "founded", founded()),
                   with_avatar(2, "m1"),
                   with_avatar(3, "m2"),
                   scaled(4, "m1"))

    assert len(published(fake_bus)) == 3
    assert published(fake_bus)[-1]["payload"]["icon"]["url"] == "https://fake.example.com/m2"


async def test_a_scaling_answers_with_the_organization_still_showing_the_image(real_store, conn):
    conn.fetchrow.return_value = {"id": "o1"}

    assert await real_store.scaled("o1", "m1", {"large"}) == {"id": "o1"}
    sql = flat(conn.fetchrow.await_args.args[0])
    assert "WHERE id = $1 AND $2 IN (profile->'avatar'->>'media_id', profile->'header'->>'media_id')" in sql
    assert conn.fetchrow.await_args.args[1:] == ("o1", "m1", {"large"})

