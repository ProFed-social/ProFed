# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime, timedelta, timezone

from profed.components.remote_outboxes import claims


def noon() -> datetime:
    return datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)


def mia() -> str:
    return "https://masto.example/users/mia"


async def replayed(fake_bus, *events) -> None:
    fake_bus.topic("remote_outbox_resolution").messages = [
        (number, state, mia(), noon(), {"cycle": 0, "attempt": 0, **payload})
        for number, (state, payload) in enumerate(events, 1)]
    await claims.rebuild()


async def test_a_look_is_remembered_with_the_turn_it_leads_to(fake_bus, store):
    await replayed(fake_bus,
                   ("attempting", {}),
                   ("succeeded", {"looked_at": noon().isoformat(),
                                  "next_due_at": (noon() + timedelta(days=2)).isoformat()}))

    assert store.looks == {mia(): (noon(), noon() + timedelta(days=2))}
    assert store.claims[mia()]["state"] == "succeeded"


async def test_a_look_that_failed_leaves_the_one_before_it(fake_bus, store):
    await replayed(fake_bus,
                   ("succeeded", {"looked_at": noon().isoformat(), "next_due_at": noon().isoformat()}),
                   ("failed", {"cycle": 1, "next_due_at": (noon() + timedelta(days=3)).isoformat()}))

    assert store.looks == {mia(): (noon(), noon())}
    assert store.claims[mia()]["state"] == "failed"

