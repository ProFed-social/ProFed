# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest
from datetime import datetime, timedelta, timezone
from profed.components.known_servers import claims
from profed.topics.common import resolution_states


NOW = datetime(2026, 9, 13, 12, 0, tzinfo=timezone.utc)

HOST = "pleroma.test"


def a_claim(cycle, attempt, emitted_at, sequence_id=1, host=HOST, state="attempting", next_due_at=None):
    return (sequence_id,
            state,
            host,
            emitted_at,
            {"cycle": cycle,
             "attempt": attempt,
             "next_due_at": next_due_at.isoformat() if next_due_at is not None else None})


@pytest.mark.asyncio
async def test_a_claim_is_remembered_with_the_time_it_was_logged(component, fake_bus):
    fake_bus.topic("known_server_resolution").messages = [a_claim(1, 2, NOW)]

    await claims.rebuild()

    assert await component.claim_of(HOST) == {"host": HOST,
                                              "cycle": 1,
                                              "attempt": 2,
                                              "state": "attempting",
                                              "first_attempt_at": NOW,
                                              "attempted_at": NOW,
                                              "settled_at": None,
                                              "next_due_at": None}


@pytest.mark.asyncio
async def test_every_result_of_an_attempt_is_written_down(component, fake_bus):
    for state in resolution_states():
        await claims.recorded(state)(HOST, {"cycle": 0, "attempt": 0}, NOW)

        assert (await component.claim_of(HOST))["state"] == state

    assert claims.handle_events.verbs == resolution_states()


@pytest.mark.asyncio
async def test_a_result_brings_the_next_turn_along(component, fake_bus):
    due = NOW + timedelta(days=2)
    fake_bus.topic("known_server_resolution").messages = [a_claim(0, 0, NOW),
                                                          a_claim(0, 0, NOW, 2, state="succeeded", next_due_at=due)]

    await claims.rebuild()

    assert (await component.claim_of(HOST))["next_due_at"] == due


@pytest.mark.asyncio
async def test_a_second_attempt_keeps_the_start_of_its_cycle(component, fake_bus):
    fake_bus.topic("known_server_resolution").messages = [a_claim(1, 0, NOW - timedelta(minutes=10)),
                                                          a_claim(1, 0, NOW - timedelta(minutes=9), 2, state="failed"),
                                                          a_claim(1, 1, NOW, 3)]

    await claims.rebuild()

    claim = await component.claim_of(HOST)
    assert (claim["first_attempt_at"], claim["attempted_at"]) == (NOW - timedelta(minutes=10), NOW)


@pytest.mark.asyncio
async def test_a_new_cycle_forgets_the_times_of_the_one_before(component, fake_bus):
    fake_bus.topic("known_server_resolution").messages = [a_claim(1, 0, NOW - timedelta(minutes=10)),
                                                          a_claim(1, 0, NOW - timedelta(minutes=9), 2, state="failed",
                                                                  next_due_at=NOW),
                                                          a_claim(2, 0, NOW, 3)]

    await claims.rebuild()

    claim = await component.claim_of(HOST)
    assert (claim["first_attempt_at"], claim["settled_at"], claim["next_due_at"]) == (NOW, None, None)


@pytest.mark.asyncio
async def test_a_malformed_claim_never_reaches_the_table(component, fake_bus):
    fake_bus.topic("known_server_resolution").messages = [(1, "claimed", HOST, NOW, {"cycle": 0, "attempt": 0}),
                                                          (2, "attempting", HOST, NOW, {"attempt": -1})]

    await claims.rebuild()

    assert await component.claim_of(HOST) is None


@pytest.mark.asyncio
async def test_every_host_keeps_its_own_claim(component, fake_bus):
    fake_bus.topic("known_server_resolution").messages = [a_claim(0, 0, NOW),
                                                          a_claim(2, 0, NOW, 2, host="mastodon.test")]

    await claims.rebuild()

    assert (await component.claim_of("mastodon.test"))["cycle"] == 2
    assert (await component.claim_of(HOST))["cycle"] == 0

