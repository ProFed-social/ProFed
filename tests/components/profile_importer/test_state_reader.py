# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime, timezone
from typing import Optional

import pytest

from profed.components.profile_importer import state_reader
from profed.models import MediaReference, UserProfile


def message(seq: int, event_type: str, object_id: str, payload: dict):
    return (seq, event_type, object_id, datetime(2026, 1, 1, tzinfo=timezone.utc), payload)


def after(fake_bus, *events: tuple[str, dict], username: str = "alice") -> None:
    fake_bus.topic("users").messages = [message(seq, event_type, username, payload)
                                        for seq, (event_type, payload) in enumerate(events, start=6)]


async def state() -> Optional[UserProfile]:
    async with state_reader.reading_state("alice") as (get_state, caught_up):
        await caught_up.wait()

        return get_state()


async def known_state() -> UserProfile:
    profile = await state()
    assert profile is not None
    return profile


@pytest.mark.asyncio
async def test_no_state_returns_none(fake_bus):
    assert await state() is None


@pytest.mark.asyncio
async def test_created_event_sets_state(fake_bus):
    after(fake_bus, ("created", {"name": "Alice"}))

    profile = await known_state()

    assert (profile.username, profile.name) == ("alice", "Alice")


@pytest.mark.asyncio
async def test_profile_edited_merges_into_state(fake_bus):
    after(fake_bus, ("created", {"name": "Alice", "summary": "X"}), ("profile_edited", {"name": "Alice Updated"}))

    profile = await known_state()

    assert (profile.name, profile.summary) == ("Alice Updated", "X")


@pytest.mark.asyncio
async def test_profile_edited_with_null_clears_field(fake_bus):
    after(fake_bus, ("created", {"name": "Alice", "summary": "X"}), ("profile_edited", {"summary": None}))

    profile = await known_state()

    assert (profile.name, profile.summary) == ("Alice", None)


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ("avatar", "header"))
@pytest.mark.parametrize("before", ({}, {"media_id": "m0", "variants": ["old"]}), ids=("none", "another"))
async def test_a_changed_picture_sets_its_reference(fake_bus, kind, before):
    after(fake_bus,
          ("created", {"name": "Alice", **({kind: before} if before else {})}),
          (f"{kind}_changed", {"media_id": "m1", "variants": ["large", "small"]}))

    profile = await known_state()

    assert getattr(profile, kind) == MediaReference(media_id="m1", variants={"large", "small"})


@pytest.mark.asyncio
@pytest.mark.parametrize("kind, other", (("avatar", "header"), ("header", "avatar")))
async def test_an_empty_change_clears_only_that_picture(fake_bus, kind, other):
    after(fake_bus,
          ("created", {"name": "Alice", "avatar": {"media_id": "m1"}, "header": {"media_id": "m1"}}),
          (f"{kind}_changed", {}))

    profile = await known_state()

    assert (getattr(profile, kind), getattr(profile, other)) == (None, MediaReference(media_id="m1"))


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ("avatar", "header"))
async def test_a_changed_picture_without_created_is_ignored(fake_bus, kind):
    after(fake_bus, (f"{kind}_changed", {}))

    assert await state() is None


@pytest.mark.asyncio
async def test_cv_changed_sets_and_clears_resume(fake_bus):
    after(fake_bus, ("created", {"name": "Alice"}), ("cv_changed", {"resume": {"experience": []}}), ("cv_changed", {}))

    assert (await known_state()).resume is None


@pytest.mark.asyncio
async def test_keys_generated_sets_keys(fake_bus):
    after(fake_bus,
          ("created", {"name": "Alice"}),
          ("keys_generated", {"public_key_pem": "PUB", "private_key_pem": "PRIV"}))

    profile = await known_state()

    assert (profile.public_key_pem, profile.private_key_pem) == ("PUB", "PRIV")


@pytest.mark.asyncio
async def test_deleted_event_clears_state(fake_bus):
    after(fake_bus, ("created", {"name": "Alice"}), ("deleted", {}))

    assert await state() is None


@pytest.mark.asyncio
async def test_events_for_other_users_are_ignored(fake_bus):
    after(fake_bus, ("created", {"name": "Bob"}), username="bob")

    assert await state() is None


@pytest.mark.asyncio
async def test_malformed_event_is_ignored(fake_bus):
    after(fake_bus,
          ("created", {"name": "Alice"}),
          ("profile_edited", {"name": 42}),
          ("profile_edited", {"name": "Alice Still"}))

    assert (await known_state()).name == "Alice Still"


@pytest.mark.asyncio
async def test_snapshot_state_is_applied(fake_bus):
    fake_bus.topic("users").snapshots = [(5, [{"username": "alice", "name": "Alice From Snapshot"}])]

    assert (await known_state()).name == "Alice From Snapshot"


@pytest.mark.asyncio
async def test_events_after_snapshot_override_snapshot(fake_bus):
    fake_bus.topic("users").snapshots = [(5, [{"username": "alice", "name": "Alice From Snapshot"}])]
    after(fake_bus, ("profile_edited", {"name": "Alice Updated"}))

    assert (await known_state()).name == "Alice Updated"


@pytest.mark.asyncio
async def test_snapshot_for_other_user_is_ignored(fake_bus):
    fake_bus.topic("users").snapshots = [(5, [{"username": "bob", "name": "Bob"}])]

    assert await state() is None


@pytest.mark.asyncio
async def test_get_state_is_usable_after_context_exit(fake_bus):
    after(fake_bus, ("created", {"name": "Alice"}))

    async with state_reader.reading_state("alice") as (get_state, caught_up):
        await caught_up.wait()

    profile = get_state()

    assert profile is not None
    assert profile.name == "Alice"

