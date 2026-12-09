# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest
from datetime import datetime, timedelta, timezone
from profed.components.me_links import claims
from profed.topics.common import resolution_states


NOW = datetime(2026, 8, 30, 12, 0, tzinfo=timezone.utc)

ACTOR = "https://p.test/users/alice"
LINK = "https://a.test/"


@pytest.mark.asyncio
async def test_a_claim_is_remembered_for_its_actor_and_link(component):
    await claims.recorded("attempting")(f"{ACTOR}|{LINK}", {"cycle": 2, "attempt": 1}, NOW)

    assert await component.claim_of(ACTOR, LINK) == {"actor_url": ACTOR,
                                                     "link_url": LINK,
                                                     "cycle": 2,
                                                     "attempt": 1,
                                                     "state": "attempting",
                                                     "first_attempt_at": NOW,
                                                     "attempted_at": NOW,
                                                     "settled_at": None,
                                                     "next_due_at": None}


@pytest.mark.asyncio
async def test_a_result_brings_the_next_turn_along(component):
    due = NOW + timedelta(days=2)
    await claims.recorded("attempting")(f"{ACTOR}|{LINK}", {"cycle": 0, "attempt": 0}, NOW)
    await claims.recorded("succeeded")(f"{ACTOR}|{LINK}",
                                       {"cycle": 0, "attempt": 0, "next_due_at": due.isoformat()},
                                       NOW)

    assert (await component.claim_of(ACTOR, LINK))["next_due_at"] == due


@pytest.mark.asyncio
async def test_the_claim_time_is_the_one_from_the_log_not_the_clock(component):
    await claims.recorded("attempting")(f"{ACTOR}|{LINK}", {"cycle": 0, "attempt": 0}, NOW)

    assert (await component.claim_of(ACTOR, LINK))["attempted_at"] == NOW


@pytest.mark.asyncio
async def test_a_later_claim_replaces_the_earlier_one(component):
    await claims.recorded("attempting")(f"{ACTOR}|{LINK}", {"cycle": 0, "attempt": 0}, NOW)
    await claims.recorded("attempting")(f"{ACTOR}|{LINK}", {"cycle": 1, "attempt": 0}, NOW)

    assert (await component.claim_of(ACTOR, LINK))["cycle"] == 1


@pytest.mark.asyncio
async def test_every_result_of_an_attempt_is_written_down(component):
    for state in resolution_states():
        await claims.recorded(state)(f"{ACTOR}|{LINK}", {"cycle": 0, "attempt": 0}, NOW)

        assert (await component.claim_of(ACTOR, LINK))["state"] == state

    assert claims.handle_events.verbs == resolution_states()


@pytest.mark.asyncio
async def test_a_second_attempt_keeps_the_start_of_its_cycle(component):
    await claims.recorded("attempting")(f"{ACTOR}|{LINK}", {"cycle": 1, "attempt": 0}, NOW)
    await claims.recorded("failed")(f"{ACTOR}|{LINK}", {"cycle": 1, "attempt": 0}, NOW + timedelta(minutes=1))
    await claims.recorded("attempting")(f"{ACTOR}|{LINK}", {"cycle": 1, "attempt": 1}, NOW + timedelta(minutes=10))

    claim = await component.claim_of(ACTOR, LINK)
    assert (claim["first_attempt_at"], claim["attempted_at"], claim["settled_at"]) == (NOW,
                                                                                       NOW + timedelta(minutes=10),
                                                                                       NOW + timedelta(minutes=1))


@pytest.mark.asyncio
async def test_a_new_cycle_forgets_the_times_of_the_one_before(component):
    await claims.recorded("attempting")(f"{ACTOR}|{LINK}", {"cycle": 1, "attempt": 0}, NOW)
    await claims.recorded("failed")(f"{ACTOR}|{LINK}", {"cycle": 1, "attempt": 0}, NOW + timedelta(minutes=1))
    await claims.recorded("attempting")(f"{ACTOR}|{LINK}", {"cycle": 2, "attempt": 0}, NOW + timedelta(hours=1))

    claim = await component.claim_of(ACTOR, LINK)
    assert (claim["first_attempt_at"], claim["settled_at"]) == (NOW + timedelta(hours=1), None)


@pytest.mark.asyncio
async def test_a_link_url_containing_the_separator_keeps_its_tail(component):
    await claims.recorded("attempting")(f"{ACTOR}|https://a.test/?a=1|2", {"cycle": 0, "attempt": 0}, NOW)

    assert await component.claim_of(ACTOR, "https://a.test/?a=1|2") is not None

