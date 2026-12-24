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

from _fakes import FakeOrganizationTree, configured


class FakeActorStore(FakeOrganizationTree):
    async def founded(self, organization):
        if organization["id"] in self.rows or organization["owner_organization"] not in (None, *self.rows):
            return None
        self.rows[organization["id"]] = dict(organization)
        return self.handles_derived(organization["id"])[0]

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

    async def organization(self, organization):
        return self.rows.get(organization)

    async def relatives(self, organization):
        parent = (self.rows.get(organization) or {}).get("owner_organization")
        return {"parent": parent if parent in self.rows else None,
                "children": sorted(child
                                   for child, row in self.rows.items()
                                   if row["owner_organization"] == organization)}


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


def founded(segment="amce", **more):
    return {"by": "alice",
            "segment": segment,
            "owner": {"user": "alice"},
            "public_key_pem": "PUBLIC KEY",
            "private_key_pem": "PRIVATE KEY",
            **more}


def affected(organization, sequence_id):
    return source_key(f"organizations|affected|{organization}").message_id(sequence_id)


def published(fake_bus):
    return fake_bus.topic("organization_actors").published


async def replayed(fake_bus, *messages):
    fake_bus.topic("organizations").messages = list(messages)
    await translator.rebuild()


async def test_a_founding_describes_the_organization(fake_bus, store):
    await replayed(fake_bus, message(1, "founded", founded(name="AMCE Solutions")))

    [event] = published(fake_bus)
    assert (event["event_type"], event["object_id"]) == ("created", "o1")
    assert {key: event["payload"][key] for key in ("id", "type", "preferredUsername", "name", "published")} == {
        "id": "https://profed.example/actors/o1",
        "type": "Organization",
        "preferredUsername": "amce_",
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
    assert (event["event_type"], event["object_id"]) == ("updated", "o1")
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
    await replayed(fake_bus, message(1, "founded", founded("press")), message(2, "deleted", {"by": "alice"}))

    assert [(event["event_type"], event["object_id"], event["payload"]) for event in published(fake_bus)][1] == (
        "deleted", "o1", {})
    assert store.rows == {}


def suborganization(segment="press", parent="o1"):
    return founded(segment, owner={"organization": parent})


def relatives_of(event):
    return (event["payload"].get("parentOrganization"), event["payload"].get("subOrganization"))


def actor(organization_id):
    return {"type": "Organization", "id": f"https://profed.example/actors/{organization_id}"}


async def test_a_suborganization_names_its_parent_and_the_parent_its_new_child(fake_bus, store):
    await replayed(fake_bus,
                   message(1, "founded", founded(name="AMCE Solutions")),
                   message(2, "founded", suborganization(), "o2"))

    [_, child, parent] = published(fake_bus)
    assert (child["event_type"], child["object_id"], relatives_of(child)) == ("created", "o2", (actor("o1"), None))
    assert (parent["event_type"], parent["object_id"]) == ("updated", "o1")
    assert relatives_of(parent) == (None, [actor("o2")])
    assert parent["payload"]["name"] == "AMCE Solutions"


async def test_the_update_of_the_parent_has_its_own_place_in_the_organizations(fake_bus, store):
    await replayed(fake_bus, message(1, "founded", founded()), message(5, "founded", suborganization(), "o2"))

    assert {source_key("organizations").message_id(5), affected("o1", 5)} <= set(
        fake_bus.topic("organization_actors")._published_ids)


async def test_a_parent_names_only_its_direct_children(fake_bus, store):
    await replayed(fake_bus,
                   message(1, "founded", founded()),
                   message(2, "founded", suborganization("press"), "o2"),
                   message(3, "founded", suborganization("dev"), "o3"),
                   message(4, "founded", suborganization("web", "o2"), "o4"))

    parents = [event for event in published(fake_bus) if event["event_type"] == "updated"]
    assert [(event["object_id"], relatives_of(event)) for event in parents][-2:] == [
        ("o1", (None, [actor("o2"), actor("o3")])),
        ("o2", (actor("o1"), [actor("o4")]))]


async def test_an_edit_keeps_the_relatives(fake_bus, store):
    await replayed(fake_bus,
                   message(1, "founded", founded()),
                   message(2, "founded", suborganization(), "o2"),
                   message(3, "profile_edited", {"by": "alice", "profile": {"slogan": "Hi"}}, "o2"))

    assert relatives_of(published(fake_bus)[-1]) == (actor("o1"), None)


async def test_a_deleted_child_leaves_its_parent(fake_bus, store):
    await replayed(fake_bus,
                   message(1, "founded", founded()),
                   message(2, "founded", suborganization(), "o2"),
                   message(3, "deleted", {"by": "alice"}, "o2"))

    [deleted, parent] = published(fake_bus)[-2:]
    assert (deleted["event_type"], deleted["object_id"]) == ("deleted", "o2")
    assert (parent["event_type"], parent["object_id"], relatives_of(parent)) == ("updated", "o1", (None, None))
    assert {affected("o1", 3), affected("o2", 3)} <= set(fake_bus.topic("organization_actors")._published_ids)


async def test_what_is_below_a_deleted_organization_goes_first(fake_bus, store):
    await replayed(fake_bus, *family(), message(4, "deleted", {"by": "alice"}))

    assert [(event["event_type"], event["object_id"]) for event in published(fake_bus)[-3:]] == [("deleted", "o3"),
                                                                                                 ("deleted", "o2"),
                                                                                                 ("deleted", "o1")]
    assert store.rows == {}


def handles(events):
    return [(event["event_type"], event["object_id"], event["payload"]["preferredUsername"]) for event in events]


def family():
    return [message(1, "founded", founded()),
            message(2, "founded", suborganization(), "o2"),
            message(3, "founded", suborganization("web", "o2"), "o3")]


async def test_a_new_name_reaches_everything_below(fake_bus, store):
    await replayed(fake_bus, *family(), message(4, "renamed", {"by": "alice", "segment": "acme"}))

    assert handles(published(fake_bus)[-3:]) == [("updated", "o1", "acme_"),
                                                 ("updated", "o2", "press.acme_"),
                                                 ("updated", "o3", "web.press.acme_")]


async def test_a_new_name_changes_nothing_but_handle_and_page(fake_bus, store):
    await replayed(fake_bus, *family()[:1], message(4, "renamed", {"by": "alice", "segment": "acme"}))

    [before, after] = [event["payload"] for event in published(fake_bus)]
    assert {key for key in before if before[key] != after[key]} == {"preferredUsername", "url"}


async def test_the_new_name_of_a_suborganization_leaves_its_parent_alone(fake_bus, store):
    renamed = {"by": "alice", "segment": "media", "parent": "o1"}

    await replayed(fake_bus, *family(), message(4, "renamed", renamed, "o2"))

    assert handles(published(fake_bus)[-2:]) == [("updated", "o2", "media.amce_"), ("updated", "o3", "web.media.amce_")]
    assert len(published(fake_bus)) == 7


async def test_what_is_founded_after_a_renaming_gets_the_new_handle(fake_bus, store):
    await replayed(fake_bus,
                   message(1, "founded", founded()),
                   message(2, "renamed", {"by": "alice", "segment": "acme"}),
                   message(3, "founded", suborganization(), "o2"))

    assert ("created", "o2", "press.acme_") in handles(published(fake_bus))


async def test_every_renamed_organization_has_its_own_place(fake_bus, store):
    await replayed(fake_bus, *family(), message(4, "renamed", {"by": "alice", "segment": "acme"}))

    assert {affected(name, 4) for name in ("o1", "o2", "o3")} <= set(
        fake_bus.topic("organization_actors")._published_ids)


def offered(to, organization, offer="f1"):
    return message(5, "transfer_offered", {"by": "alice", "offer": offer, "to": to}, organization)


def accepted(to, organization, offer="f1", **place):
    return message(6,
                   "transfer_accepted",
                   {"by": "bob", "offer": offer, "initiator": "alice", "to": to, **place},
                   organization)


def beta():
    return message(4, "founded", founded("beta", owner={"user": "bob"}), "o5")


async def test_an_organization_that_is_taken_in_moves_with_everything_below(fake_bus, store):
    to = {"organization": "o5"}

    await replayed(fake_bus, *family(), beta(), offered(to, "o2"), accepted(to, "o2", segment="media"))

    [moved, below, taking_in, former] = published(fake_bus)[-4:]
    assert handles([moved, below, taking_in, former]) == [("updated", "o2", "media.beta_"),
                                                          ("updated", "o3", "web.media.beta_"),
                                                          ("updated", "o5", "beta_"),
                                                          ("updated", "o1", "amce_")]
    assert [relatives_of(event) for event in (moved, below, taking_in, former)] == [
        (actor("o5"), [actor("o3")]), (actor("o2"), None), (None, [actor("o2")]), (None, None)]
    assert {affected(name, 6) for name in ("o1", "o2", "o3", "o5")} <= set(
        fake_bus.topic("organization_actors")._published_ids)


async def test_a_suborganization_may_stand_on_its_own(fake_bus, store):
    to = {"user": "bob"}

    await replayed(fake_bus, *family(), offered(to, "o2"), accepted(to, "o2", segment="press"))

    assert handles(published(fake_bus)[-3:]) == [("updated", "o2", "press_"),
                                                 ("updated", "o3", "web.press_"),
                                                 ("updated", "o1", "amce_")]
    assert relatives_of(published(fake_bus)[-3]) == (None, [actor("o3")])


async def test_a_new_owner_alone_changes_no_description(fake_bus, store):
    to = {"user": "bob"}

    await replayed(fake_bus, *family(), offered(to, "o1"), accepted(to, "o1"))

    assert len(published(fake_bus)) == 5
    assert store.rows["o1"]["owner_user"] == "bob"


async def test_an_acceptance_counts_only_while_the_offer_is_open(fake_bus, store):
    to = {"organization": "o5"}

    await replayed(fake_bus,
                   *family(),
                   beta(),
                   offered(to, "o2"),
                   message(5, "transfer_withdrawn", {"by": "alice", "offer": "f1"}, "o2"),
                   accepted(to, "o2", segment="media"))

    assert store.rows["o2"]["owner_organization"] == "o1"
    assert len(published(fake_bus)) == 6


async def test_of_two_offers_that_make_a_circle_only_the_first_counts(fake_bus, store):
    await replayed(fake_bus,
                   *family(),
                   beta(),
                   offered({"organization": "o5"}, "o1"),
                   offered({"organization": "o3"}, "o5", "f2"),
                   accepted({"organization": "o3"}, "o5", "f2", segment="beta"),
                   accepted({"organization": "o5"}, "o1", segment="amce"))

    assert {name: row["handle"] for name, row in store.rows.items()} == {"o1": "amce.beta_",
                                                                         "o2": "press.amce.beta_",
                                                                         "o3": "web.press.amce.beta_",
                                                                         "o5": "beta_"}


async def test_the_configured_admin_owns_the_organization(fake_bus, store):
    await replayed(fake_bus, *family()[:1], message(2, "admin_configured", {"admin": "root"}))

    assert store.rows["o1"]["owner_user"] == "root"
    assert len(published(fake_bus)) == 1


async def test_a_name_meant_for_another_place_changes_nothing(fake_bus, store):
    await replayed(fake_bus, *family(), message(4, "renamed", {"by": "alice", "segment": "media"}, "o2"))

    assert store.rows["o2"]["handle"] == "press.amce_"
    assert len(published(fake_bus)) == 5


async def test_nothing_is_founded_below_an_organization_that_is_gone(fake_bus, store):
    await replayed(fake_bus,
                   message(1, "founded", founded()),
                   message(2, "deleted", {"by": "alice"}),
                   message(3, "founded", suborganization(), "o2"))

    assert [event["event_type"] for event in published(fake_bus)] == ["created", "deleted"]


async def test_a_new_name_for_an_unknown_organization_says_nothing(fake_bus, store):
    await replayed(fake_bus, message(4, "renamed", {"by": "alice", "segment": "acme"}))

    assert published(fake_bus) == []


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
    connection.fetch = AsyncMock(return_value=[])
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

    assert "UNLOGGED TABLE IF NOT EXISTS organization_actor.organizations " in flat(
        conn.execute.await_args_list[0].args[0])


async def test_a_founding_is_stored_once(real_store, conn):
    await real_store.founded({"id": "o1",
                              "segment": "amce",
                              "profile": {},
                              "public_key_pem": "PUBLIC KEY",
                              "published": "2026"})

    assert "ON CONFLICT (id) DO NOTHING RETURNING id, handle" in flat(conn.fetchrow.await_args.args[0])
    assert conn.fetchrow.await_args.args[1:] == ("o1", "amce", None, {}, "PUBLIC KEY", "2026")


async def test_a_founding_keeps_the_parent_and_continues_its_handle(real_store, conn):
    conn.fetchrow.return_value = {"id": "o2", "handle": "press.amce_"}

    assert await real_store.founded({"id": "o2",
                                     "segment": "press",
                                     "profile": {},
                                     "public_key_pem": "PUBLIC KEY",
                                     "published": "2026",
                                     "owner_organization": "o1"}) == {"id": "o2", "handle": "press.amce_"}

    sql = flat(conn.fetchrow.await_args.args[0])
    assert "(id, segment, handle, profile, public_key_pem, published, owner_organization)" in sql
    assert ("$2::text || COALESCE((SELECT '.' || above.handle FROM organization_actor.organizations AS above "
            "WHERE above.id = $3::text), '_')") in sql
    assert "WHERE $3::text IS NULL OR EXISTS (SELECT 1 FROM organization_actor.organizations AS known" in sql
    assert conn.fetchrow.await_args.args[3] == "o1"


async def test_the_tables_know_owners_and_offers(real_store, conn):
    await real_store.ensure_schema()

    [organizations, offers] = [flat(call.args[0]) for call in conn.execute.await_args_list]
    assert "owner_user TEXT, owner_organization TEXT" in organizations
    assert "organization_actor.organization_offers" in offers


async def test_relatives_are_the_parent_and_the_direct_children(real_store, conn):
    conn.fetchrow.return_value = {"parent": "o1", "children": ["o3"]}

    assert await real_store.relatives("o2") == {"parent": "o1", "children": ["o3"]}
    sql = flat(conn.fetchrow.await_args.args[0])
    assert "SELECT above.id FROM" in sql
    assert "SELECT below.id FROM" in sql
    assert "above.id = own.owner_organization" in sql
    assert "below.owner_organization = own.id ORDER BY below.handle" in sql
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

