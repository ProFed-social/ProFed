# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime, timezone
from unittest.mock import AsyncMock

import pytest

from profed.components.api.c2s.shared.organizations import projection
from profed.components.api.c2s.shared.organizations import storage as organizations_storage


def message(sequence, event_type, payload, organization="o1"):
    return (sequence, event_type, organization, datetime(2026, 12, 18, tzinfo=timezone.utc), payload)


def founded(**changes):
    return {"by": "alice",
            "handle": "amce_",
            "owner": {"user": "alice"},
            "public_key_pem": "PUBLIC",
            "private_key_pem": "PRIVATE",
            **changes}


@pytest.fixture
def store(monkeypatch):
    recorded = AsyncMock()
    monkeypatch.setattr(organizations_storage, "storage", AsyncMock(return_value=recorded))
    return recorded


async def replayed(fake_bus, *messages):
    fake_bus.topic("organizations").messages = list(messages)
    await projection.rebuild()


async def test_the_schema_comes_first(fake_bus, store):
    await replayed(fake_bus)

    store.ensure_schema.assert_awaited_once()


async def test_a_founding_stores_handle_owner_and_name(fake_bus, store):
    await replayed(fake_bus, message(1, "founded", founded(name="AMCE")))

    store.founded.assert_awaited_once_with("o1", "amce_", {"user": "alice"}, {"name": "AMCE"})


async def test_a_founding_without_name_starts_with_an_empty_profile(fake_bus, store):
    await replayed(fake_bus, message(1, "founded", founded(handle="press.amce_", owner={"organization": "o0"})))

    store.founded.assert_awaited_once_with("o1", "press.amce_", {"organization": "o0"}, {})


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

    store.offered.assert_awaited_once_with("o1", "f1", "bob", "mia")


@pytest.mark.parametrize("verb", ["transfer_withdrawn", "transfer_declined"])
async def test_a_closed_offer_is_removed(fake_bus, store, verb):
    await replayed(fake_bus, message(1, verb, {"by": "alice", "offer": "f1"}))

    store.closed.assert_awaited_once_with("o1", "f1")


async def test_an_accepted_offer_changes_the_owner(fake_bus, store):
    await replayed(fake_bus, message(1, "transfer_accepted", {"by": "bob", "offer": "f1", "initiator": "alice"}))

    store.accepted.assert_awaited_once_with("o1", "f1")


async def test_the_configured_admin_becomes_owner(fake_bus, store):
    await replayed(fake_bus, message(1, "admin_configured", {"admin": "root"}))

    store.configured.assert_awaited_once_with("o1", "root")


async def test_a_deletion_removes_the_organization(fake_bus, store):
    await replayed(fake_bus, message(1, "deleted", {"by": "alice"}))

    store.deleted.assert_awaited_once_with("o1")


async def test_a_malformed_event_is_skipped(fake_bus, store):
    await replayed(fake_bus, message(1, "role_granted", {"by": "alice", "user": "bob", "role": "owner"}))

    store.granted.assert_not_awaited()


async def test_a_finished_scaling_is_stored(fake_bus, store):
    await replayed(fake_bus, message(1, "image_scaled", {"media_id": "m1", "variants": ["large"]}))

    store.scaled.assert_awaited_once_with("o1", "m1", {"large"})

