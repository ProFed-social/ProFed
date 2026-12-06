# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest
from datetime import datetime, timedelta, timezone
from profed.components.link_previews import claims


LINK = "https://news.example/a"

NOW = datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc)


def a_claim(cycle, attempt, emitted_at, sequence_id=1, link_url=LINK):
    return (sequence_id, "claimed", link_url, emitted_at, {"cycle": cycle, "attempt": attempt})


@pytest.mark.asyncio
async def test_a_claim_is_remembered_with_the_time_it_was_logged(component, fake_bus):
    fake_bus.topic("link_preview_resolution").messages = [a_claim(1, 2, NOW)]

    await claims.rebuild()

    assert component.claims[LINK] == {"link_url": LINK, "cycle": 1, "attempt": 2, "claimed_at": NOW}


@pytest.mark.asyncio
async def test_the_latest_claim_wins(component, fake_bus):
    fake_bus.topic("link_preview_resolution").messages = [a_claim(0, 0, NOW - timedelta(hours=2), 1),
                                                          a_claim(0, 1, NOW - timedelta(hours=1), 2),
                                                          a_claim(1, 0, NOW, 3)]

    await claims.rebuild()

    assert (component.claims[LINK]["cycle"], component.claims[LINK]["attempt"]) == (1, 0)
    assert component.claims[LINK]["claimed_at"] == NOW


@pytest.mark.asyncio
async def test_every_link_keeps_its_own_claim(component, fake_bus):
    other = "https://news.example/b"
    fake_bus.topic("link_preview_resolution").messages = [a_claim(0, 0, NOW, 1),
                                                          a_claim(2, 0, NOW, 2, other)]

    await claims.rebuild()

    assert sorted(component.claims) == [LINK, other]
    assert component.claims[other]["cycle"] == 2


@pytest.mark.asyncio
async def test_the_claim_time_is_the_event_time_not_the_wall_clock(component, fake_bus):
    logged = NOW - timedelta(days=40)
    fake_bus.topic("link_preview_resolution").messages = [a_claim(0, 0, logged)]

    await claims.rebuild()

    assert component.claims[LINK]["claimed_at"] == logged


@pytest.mark.asyncio
async def test_a_malformed_claim_never_reaches_the_table(component, fake_bus):
    fake_bus.topic("link_preview_resolution").messages = [(1, "claimed", LINK, NOW, {"cycle": 0}),
                                                          (2, "released", LINK, NOW, {"cycle": 0, "attempt": 0})]

    await claims.rebuild()

    assert component.claims == {}

