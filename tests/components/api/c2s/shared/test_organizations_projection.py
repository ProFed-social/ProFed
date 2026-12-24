# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime, timezone
from unittest.mock import AsyncMock, call

import pytest

from profed.components.api.c2s.shared.organizations import names as organizations_names
from profed.components.api.c2s.shared.organizations import projection
from profed.components.api.c2s.shared.organizations import storage as organizations_storage


def at():
    return datetime(2026, 12, 18, tzinfo=timezone.utc)


def message(sequence, event_type, payload, organization="o1"):
    return (sequence, event_type, organization, at(), payload)


def founded(**changes):
    return {"by": "alice",
            "segment": "amce",
            "owner": {"user": "alice"},
            "public_key_pem": "PUBLIC",
            "private_key_pem": "PRIVATE",
            **changes}


@pytest.fixture
def store(monkeypatch):
    recorded = AsyncMock()
    monkeypatch.setattr(organizations_storage, "storage", AsyncMock(return_value=recorded))
    return recorded


@pytest.fixture(autouse=True)
def names(monkeypatch):
    recorded = AsyncMock()
    monkeypatch.setattr(organizations_names, "storage", AsyncMock(return_value=recorded))
    return recorded


async def replayed(fake_bus, *messages):
    fake_bus.topic("organizations").messages = list(messages)
    await projection.rebuild()


async def test_the_schema_comes_first(fake_bus, store, names):
    await replayed(fake_bus)

    store.ensure_schema.assert_awaited_once()
    names.ensure_schema.assert_awaited_once()


async def test_both_storages_are_opened(monkeypatch):
    opened = [AsyncMock(), AsyncMock()]
    monkeypatch.setattr(organizations_storage, "init", opened[0])
    monkeypatch.setattr(organizations_names, "init", opened[1])

    await projection.init({"database": "api"})

    assert [init.await_args_list for init in opened] == [[call({"database": "api"})]] * 2


async def test_a_founding_stores_name_part_owner_and_name(fake_bus, store):
    await replayed(fake_bus, message(1, "founded", founded(name="AMCE")))

    store.founded.assert_awaited_once_with("o1", "amce", {"user": "alice"}, {"name": "AMCE"})


async def test_a_founding_without_name_starts_with_an_empty_profile(fake_bus, store):
    await replayed(fake_bus, message(1, "founded", founded(segment="press", owner={"organization": "o0"})))

    store.founded.assert_awaited_once_with("o1", "press", {"organization": "o0"}, {})


async def test_a_profile_edit_stores_the_changes(fake_bus, store):
    await replayed(fake_bus, message(1, "profile_edited", {"by": "alice", "profile": {"slogan": "Things"}}))

    store.edited.assert_awaited_once_with("o1", {"slogan": "Things"})


async def test_a_granted_role_is_stored(fake_bus, store):
    await replayed(fake_bus, message(1, "role_granted", {"by": "alice", "user": "bob", "role": "member"}))

    store.granted.assert_awaited_once_with("o1", "bob", "member")


async def test_a_revoked_role_is_removed(fake_bus, store):
    await replayed(fake_bus, message(1, "role_revoked", {"by": "alice", "user": "bob", "role": "member"}))

    store.revoked.assert_awaited_once_with("o1", "bob", "member")


async def test_an_offer_is_stored_with_its_recipient(fake_bus, store):
    await replayed(fake_bus, message(1, "transfer_offered", {"by": "mia", "offer": "f1", "to": {"user": "bob"}}))

    store.offered.assert_awaited_once_with("o1", "f1", {"user": "bob"}, "mia")


@pytest.mark.parametrize("verb", ["transfer_withdrawn", "transfer_declined"])
async def test_a_closed_offer_is_removed(fake_bus, store, verb):
    await replayed(fake_bus, message(1, verb, {"by": "alice", "offer": "f1"}))

    store.closed.assert_awaited_once_with("o1", "f1")


def accepted(to, **changes):
    return {"by": "bob", "offer": "f1", "initiator": "alice", "to": to, **changes}


async def test_an_accepted_offer_changes_the_owner(fake_bus, store):
    await replayed(fake_bus, message(1, "transfer_accepted", accepted({"user": "bob"})))

    store.accepted.assert_awaited_once_with("o1", "f1", None)


@pytest.mark.parametrize("to, parent", [({"user": "bob"}, None), ({"organization": "o5"}, "o5")])
async def test_an_organization_moves_with_its_name(fake_bus, store, names, to, parent):
    store.accepted.return_value = {"former": "o0", "organizations": []}

    await replayed(fake_bus, message(1, "transfer_accepted", accepted(to, segment="acme")))

    store.accepted.assert_awaited_once_with("o1", "f1", "acme")
    names.exchanged.assert_awaited_once_with("o1", parent, "acme", at())
    names.wasted.assert_not_awaited()


async def test_an_acceptance_that_came_too_late_wastes_its_claim(fake_bus, store, names):
    store.accepted.return_value = None

    await replayed(fake_bus, message(1, "transfer_accepted", accepted({"organization": "o5"}, segment="acme")))

    names.wasted.assert_awaited_once_with("o5", "acme")
    names.exchanged.assert_not_awaited()


@pytest.mark.parametrize("moved", [None, {"former": None, "organizations": []}])
async def test_a_new_owner_alone_does_not_touch_the_names(fake_bus, store, names, moved):
    store.accepted.return_value = moved

    await replayed(fake_bus, message(1, "transfer_accepted", accepted({"user": "bob"})))

    assert [made[0] for made in names.mock_calls] == ["ensure_schema"]


async def test_the_configured_admin_becomes_owner(fake_bus, store):
    await replayed(fake_bus, message(1, "admin_configured", {"admin": "root"}))

    store.configured.assert_awaited_once_with("o1", "root")


async def test_a_deletion_removes_the_organization_and_releases_its_names(fake_bus, store, names):
    store.deleted.return_value = [{"id": "o2"}, {"id": "o1"}]

    await replayed(fake_bus, message(1, "deleted", {"by": "alice"}))

    store.deleted.assert_awaited_once_with("o1")
    names.released.assert_awaited_once_with(["o2", "o1"], at())


@pytest.mark.parametrize("owner, parent", [({"user": "alice"}, None), ({"organization": "o0"}, "o0")])
async def test_a_founding_claims_the_name(fake_bus, store, names, owner, parent):
    store.founded.return_value = True

    await replayed(fake_bus, message(1, "founded", founded(owner=owner)))

    names.claimed.assert_awaited_once_with("o1", parent, "amce")


async def test_a_founding_that_does_not_count_claims_nothing(fake_bus, store, names):
    store.founded.return_value = False

    await replayed(fake_bus, message(1, "founded", founded(owner={"organization": "gone"})))

    names.claimed.assert_not_awaited()


@pytest.mark.parametrize("payload, parent", [({"by": "alice", "segment": "acme"}, None),
                                             ({"by": "alice", "segment": "acme", "parent": "o0"}, "o0")])
async def test_a_renaming_exchanges_the_names(fake_bus, store, names, payload, parent):
    store.renamed.return_value = [{"id": "o1"}]

    await replayed(fake_bus, message(1, "renamed", payload))

    store.renamed.assert_awaited_once_with("o1", parent, "acme")
    names.exchanged.assert_awaited_once_with("o1", parent, "acme", at())
    names.wasted.assert_not_awaited()


async def test_a_name_for_an_organization_that_is_gone_or_has_moved_is_wasted(fake_bus, store, names):
    store.renamed.return_value = []

    await replayed(fake_bus, message(1, "renamed", {"by": "alice", "segment": "acme", "parent": "o0"}))

    names.wasted.assert_awaited_once_with("o0", "acme")
    names.exchanged.assert_not_awaited()


async def test_a_malformed_event_is_skipped(fake_bus, store):
    await replayed(fake_bus, message(1, "role_granted", {"by": "alice", "user": "bob", "role": "owner"}))

    store.granted.assert_not_awaited()


async def test_a_finished_scaling_is_stored(fake_bus, store):
    await replayed(fake_bus, message(1, "image_scaled", {"media_id": "m1", "variants": ["large"]}))

    store.scaled.assert_awaited_once_with("o1", "m1", {"large"})

