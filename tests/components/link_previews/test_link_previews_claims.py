# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest
from datetime import datetime, timedelta, timezone
from profed.components.link_previews import claims


LINK = "https://news.example/a"

NOW = datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc)


def a_claim(cycle, attempt, emitted_at, sequence_id=1, link_url=LINK, state="attempting", next_due_at=None):
    return (sequence_id,
            state,
            link_url,
            emitted_at,
            {"cycle": cycle,
             "attempt": attempt,
             "next_due_at": next_due_at.isoformat() if next_due_at is not None else None})


@pytest.mark.asyncio
async def test_a_claim_is_remembered_with_the_time_it_was_logged(component, fake_bus):
    fake_bus.topic("link_preview_resolution").messages = [a_claim(1, 2, NOW)]

    await claims.rebuild()

    assert component.claims[LINK] == {"link_url": LINK,
                                      "cycle": 1,
                                      "attempt": 2,
                                      "state": "attempting",
                                      "first_attempt_at": NOW,
                                      "attempted_at": NOW,
                                      "settled_at": None,
                                      "next_due_at": None}


@pytest.mark.asyncio
async def test_the_latest_claim_wins(component, fake_bus):
    fake_bus.topic("link_preview_resolution").messages = [a_claim(0, 0, NOW - timedelta(hours=2), 1),
                                                          a_claim(0, 1, NOW - timedelta(hours=1), 2),
                                                          a_claim(1, 0, NOW, 3)]

    await claims.rebuild()

    assert (component.claims[LINK]["cycle"], component.claims[LINK]["attempt"]) == (1, 0)
    assert component.claims[LINK]["attempted_at"] == NOW


@pytest.mark.asyncio
async def test_every_link_keeps_its_own_claim(component, fake_bus):
    other = "https://news.example/b"
    fake_bus.topic("link_preview_resolution").messages = [a_claim(0, 0, NOW, 1), a_claim(2, 0, NOW, 2, other)]

    await claims.rebuild()

    assert sorted(component.claims) == [LINK, other]
    assert component.claims[other]["cycle"] == 2


@pytest.mark.asyncio
async def test_the_claim_time_is_the_event_time_not_the_wall_clock(component, fake_bus):
    logged = NOW - timedelta(days=40)
    fake_bus.topic("link_preview_resolution").messages = [a_claim(0, 0, logged)]

    await claims.rebuild()

    assert component.claims[LINK]["attempted_at"] == logged


@pytest.mark.asyncio
async def test_a_malformed_claim_never_reaches_the_table(component, fake_bus):
    fake_bus.topic("link_preview_resolution").messages = [(1, "claimed", LINK, NOW, {"cycle": 0}),
                                                          (2, "released", LINK, NOW, {"cycle": 0, "attempt": 0})]

    await claims.rebuild()

    assert component.claims == {}


@pytest.mark.asyncio
async def test_the_result_of_an_attempt_is_remembered_beside_it(component, fake_bus):
    fake_bus.topic("link_preview_resolution").messages = [a_claim(1, 0, NOW - timedelta(seconds=5)),
                                                          a_claim(1, 0, NOW, 2, state="succeeded")]

    await claims.rebuild()

    assert component.claims[LINK]["state"] == "succeeded"
    assert component.claims[LINK]["settled_at"] == NOW


@pytest.mark.asyncio
async def test_a_result_brings_the_next_turn_along(component, fake_bus):
    due = NOW + timedelta(hours=4)
    fake_bus.topic("link_preview_resolution").messages = [a_claim(1, 0, NOW - timedelta(seconds=5)),
                                                          a_claim(1, 0, NOW, 2, state="succeeded", next_due_at=due)]

    await claims.rebuild()

    assert component.claims[LINK]["next_due_at"] == due


@pytest.mark.asyncio
async def test_a_next_attempt_keeps_the_turn_the_result_before_asked_for(component, fake_bus):
    due = NOW + timedelta(minutes=5)
    fake_bus.topic("link_preview_resolution").messages = [a_claim(1, 0, NOW - timedelta(minutes=10)),
                                                          a_claim(1, 0, NOW - timedelta(minutes=9), 2,
                                                                  state="failed", next_due_at=due),
                                                          a_claim(1, 1, NOW, 3)]

    await claims.rebuild()

    assert component.claims[LINK]["next_due_at"] == due


@pytest.mark.asyncio
async def test_a_new_cycle_forgets_the_turn_of_the_one_before(component, fake_bus):
    fake_bus.topic("link_preview_resolution").messages = [a_claim(1, 0, NOW - timedelta(minutes=10)),
                                                          a_claim(1, 0, NOW - timedelta(minutes=9), 2,
                                                                  state="failed",
                                                                  next_due_at=NOW + timedelta(minutes=5)),
                                                          a_claim(2, 0, NOW, 3)]

    await claims.rebuild()

    assert component.claims[LINK]["next_due_at"] is None


@pytest.mark.asyncio
async def test_a_second_attempt_keeps_the_start_of_its_cycle(component, fake_bus):
    fake_bus.topic("link_preview_resolution").messages = [a_claim(1, 0, NOW - timedelta(minutes=10)),
                                                          a_claim(1, 0, NOW - timedelta(minutes=9), 2, state="failed"),
                                                          a_claim(1, 1, NOW, 3)]

    await claims.rebuild()

    assert component.claims[LINK]["first_attempt_at"] == NOW - timedelta(minutes=10)
    assert component.claims[LINK]["attempted_at"] == NOW
    assert component.claims[LINK]["settled_at"] == NOW - timedelta(minutes=9)


@pytest.mark.asyncio
async def test_a_new_cycle_forgets_the_times_of_the_one_before(component, fake_bus):
    fake_bus.topic("link_preview_resolution").messages = [a_claim(1, 0, NOW - timedelta(minutes=10)),
                                                          a_claim(1, 0, NOW - timedelta(minutes=9), 2, state="failed"),
                                                          a_claim(2, 0, NOW, 3)]

    await claims.rebuild()

    assert component.claims[LINK]["first_attempt_at"] == NOW
    assert component.claims[LINK]["settled_at"] is None


@pytest.mark.asyncio
async def test_a_result_does_not_move_the_start_of_the_attempt(component, fake_bus):
    fake_bus.topic("link_preview_resolution").messages = [a_claim(1, 0, NOW - timedelta(seconds=5)),
                                                          a_claim(1, 0, NOW, 2, state="failed")]

    await claims.rebuild()

    assert component.claims[LINK]["attempted_at"] == NOW - timedelta(seconds=5)
    assert component.claims[LINK]["first_attempt_at"] == NOW - timedelta(seconds=5)

