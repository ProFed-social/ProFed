# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime, timedelta, timezone
from profed.components.reaction_collections import claims


def a_note() -> str:
    return "https://remote.example/notes/7"


def noon() -> datetime:
    return datetime(2026, 9, 15, 12, 0, tzinfo=timezone.utc)


def logged(number, state, **rest) -> tuple:
    return (number, state, a_note(), noon(), {"object_url": a_note(), "cycle": 0, "attempt": 0, **rest})


async def replayed(fake_bus, *events) -> None:
    fake_bus.topic("reactions_resolution").messages = list(events)

    await claims.rebuild()


async def test_a_result_is_remembered_with_what_was_seen(fake_bus, store):
    await replayed(fake_bus,
                   logged(1, "attempting"),
                   logged(2, "succeeded", stable_since=noon().isoformat(), content_hash="cafe"))

    assert store.claims[a_note()]["state"] == "succeeded"
    assert store.readings[a_note()] == {"object_url": a_note(), "stable_since": noon(), "content_hash": "cafe"}


async def test_a_result_that_saw_nothing_still_says_since_when_nothing_changed(fake_bus, store):
    await replayed(fake_bus, logged(1, "failed", stable_since=noon().isoformat(), content_hash=None))

    assert store.readings[a_note()] == {"object_url": a_note(), "stable_since": noon(), "content_hash": None}


async def test_a_claim_says_nothing_about_what_was_seen(fake_bus, store):
    await replayed(fake_bus, logged(1, "attempting"))

    assert store.readings == {}


async def test_a_claim_keeps_what_was_seen_before(fake_bus, store):
    since = noon() - timedelta(days=3)

    await replayed(fake_bus,
                   logged(1, "succeeded", stable_since=since.isoformat(), content_hash="cafe"),
                   logged(2, "attempting", cycle=1))

    assert store.readings[a_note()] == {"object_url": a_note(), "stable_since": since, "content_hash": "cafe"}

