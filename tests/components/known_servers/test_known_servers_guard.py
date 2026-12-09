# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest
from datetime import datetime, timedelta, timezone
from profed.components.known_servers import guard, worker


NOW = datetime(2026, 9, 13, 12, 0, tzinfo=timezone.utc)

CONFIG = {"lease": 300.0}

HOST = "a.test"


async def _claim(component, state, next_due_at, logged_at=NOW, host=HOST):
    await component.record_resolution(host, 0, 0, "attempting", logged_at, None)

    if state != "attempting":
        await component.record_resolution(host, 0, 0, state, logged_at, next_due_at)


@pytest.mark.asyncio
async def test_a_host_nobody_looked_at_yet_is_submitted(component):
    await component.remember_host(HOST)

    assert await guard.submit_due(CONFIG, NOW) == 1
    assert worker.workers().submitted == [HOST]


@pytest.mark.asyncio
async def test_a_host_that_waits_for_its_turn_is_not_submitted_again(component):
    await component.remember_host(HOST)
    await _claim(component, "succeeded", NOW + timedelta(days=1))

    assert await guard.submit_due(CONFIG, NOW) == 0


@pytest.mark.asyncio
async def test_a_host_whose_turn_has_come_is_submitted(component):
    await component.remember_host(HOST)
    await _claim(component, "succeeded", NOW)

    assert await guard.submit_due(CONFIG, NOW) == 1
    assert worker.workers().submitted == [HOST]


@pytest.mark.asyncio
async def test_a_host_somebody_is_checking_is_left_alone(component):
    await component.remember_host(HOST)
    await _claim(component, "attempting", None, logged_at=NOW - timedelta(seconds=10))

    assert await guard.submit_due(CONFIG, NOW) == 0


@pytest.mark.asyncio
async def test_a_check_nobody_finished_is_submitted_again(component):
    await component.remember_host(HOST)
    await _claim(component, "attempting", None, logged_at=NOW - timedelta(hours=1))

    assert await guard.submit_due(CONFIG, NOW) == 1


@pytest.mark.asyncio
async def test_a_lost_host_is_never_submitted_again(component):
    await component.remember_host(HOST)
    await _claim(component, "failed", NOW - timedelta(days=1))
    await component.forget_host(HOST)

    assert await guard.sweep(CONFIG) == 0


@pytest.mark.asyncio
async def test_our_own_host_is_never_submitted(component):
    await component.remember_host("example.com")

    assert await guard.submit_due(CONFIG, NOW) == 0
    assert worker.workers().submitted == []


@pytest.mark.asyncio
async def test_our_own_host_is_not_submitted_when_its_turn_has_come(component):
    await component.remember_host("example.com")
    await _claim(component, "succeeded", NOW - timedelta(days=1), host="example.com")

    assert await guard.submit_due(CONFIG, NOW) == 0
    assert worker.workers().submitted == []

