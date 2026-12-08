# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest
from datetime import datetime, timezone
from profed.components.me_links import claims


NOW = datetime(2026, 8, 30, 12, 0, tzinfo=timezone.utc)

ACTOR = "https://p.test/users/alice"
LINK = "https://a.test/"


@pytest.mark.asyncio
async def test_a_claim_is_remembered_for_its_actor_and_link(component):
    await claims.remember_claim(f"{ACTOR}|{LINK}", {"cycle": 2, "attempt": 1}, NOW)

    assert await component.claim_of(ACTOR, LINK) == {"actor_url": ACTOR,
                                                     "link_url": LINK,
                                                     "cycle": 2,
                                                     "attempt": 1,
                                                     "claimed_at": NOW}


@pytest.mark.asyncio
async def test_the_claim_time_is_the_one_from_the_log_not_the_clock(component):
    await claims.remember_claim(f"{ACTOR}|{LINK}", {"cycle": 0, "attempt": 0}, NOW)

    assert (await component.claim_of(ACTOR, LINK))["claimed_at"] == NOW


@pytest.mark.asyncio
async def test_a_later_claim_replaces_the_earlier_one(component):
    await claims.remember_claim(f"{ACTOR}|{LINK}", {"cycle": 0, "attempt": 0}, NOW)
    await claims.remember_claim(f"{ACTOR}|{LINK}", {"cycle": 1, "attempt": 0}, NOW)

    assert (await component.claim_of(ACTOR, LINK))["cycle"] == 1


@pytest.mark.asyncio
async def test_a_link_url_containing_the_separator_keeps_its_tail(component):
    await claims.remember_claim(f"{ACTOR}|https://a.test/?a=1|2", {"cycle": 0, "attempt": 0}, NOW)

    assert await component.claim_of(ACTOR, "https://a.test/?a=1|2") is not None

