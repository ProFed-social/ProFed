# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio
import pytest
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock
from profed.components.link_previews import guard, worker


NOTE = "https://remote.example/notes/7"

LINK = "https://news.example/a"

OTHER = "https://news.example/b"

NOW = datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc)


def published(fake_bus):
    return [(message["event_type"], message["object_id"]) for message in fake_bus.topic("link_previews").published]


async def a_preview(component, link_url):
    await component.record_preview(link_url,
                                   "fetched",
                                   {"type": "link"},
                                   NOW - timedelta(days=1),
                                   NOW - timedelta(days=1),
                                   None,
                                   None,
                                   None)


async def a_claim(component, link_url, state, next_due_at, logged_at=None):
    await component.record_resolution(link_url, 0, 0, "attempting", logged_at or NOW - timedelta(days=1), None)

    if state != "attempting":
        await component.record_resolution(link_url, 0, 0, state, logged_at or NOW - timedelta(days=1), next_due_at)


@pytest.mark.asyncio
async def test_a_link_nobody_looked_at_yet_is_submitted(component):
    await component.replace_links(NOTE, [LINK, OTHER])

    assert await guard.submit_due(NOW) == 2
    assert sorted(worker.workers().submitted) == [LINK, OTHER]


@pytest.mark.asyncio
async def test_a_link_in_two_objects_is_submitted_once(component):
    await component.replace_links(NOTE, [LINK])
    await component.replace_links("https://remote.example/notes/8", [LINK])

    assert await guard.submit_due(NOW) == 1


@pytest.mark.asyncio
async def test_a_link_that_waits_for_its_next_turn_stays_alone(component):
    await component.replace_links(NOTE, [LINK])
    await a_claim(component, LINK, "succeeded", NOW + timedelta(hours=1))

    assert await guard.submit_due(NOW) == 0
    assert worker.workers().submitted == []


@pytest.mark.asyncio
async def test_a_link_whose_turn_has_come_is_submitted(component):
    await component.replace_links(NOTE, [LINK])
    await a_claim(component, LINK, "succeeded", NOW)

    assert await guard.submit_due(NOW) == 1
    assert worker.workers().submitted == [LINK]


@pytest.mark.asyncio
async def test_a_link_that_is_being_looked_at_is_left_alone(component):
    await component.replace_links(NOTE, [LINK])
    await a_claim(component, LINK, "attempting", None, logged_at=NOW - timedelta(seconds=10))

    assert await guard.submit_due(NOW) == 0


@pytest.mark.asyncio
async def test_a_claim_nobody_finished_is_submitted_again(component):
    await component.replace_links(NOTE, [LINK])
    await a_claim(component, LINK, "attempting", None, logged_at=NOW - timedelta(hours=1))

    assert await guard.submit_due(NOW) == 1


@pytest.mark.asyncio
async def test_a_result_without_a_next_turn_counts_as_due(component):
    await component.replace_links(NOTE, [LINK])
    await a_claim(component, LINK, "succeeded", None)

    assert await guard.submit_due(NOW) == 1


@pytest.mark.asyncio
async def test_a_preview_nobody_links_any_more_is_deleted(component, fake_bus):
    await a_preview(component, LINK)

    assert await guard.forget_orphans() == 1
    assert worker.workers().submitted == []
    assert published(fake_bus) == [("deleted", LINK)]


@pytest.mark.asyncio
async def test_a_preview_that_is_still_linked_is_never_deleted(component, fake_bus):
    await component.replace_links(NOTE, [LINK])
    await a_preview(component, LINK)

    assert await guard.forget_orphans() == 0
    assert published(fake_bus) == []


@pytest.mark.asyncio
async def test_the_sweep_counts_both_kinds_of_work(component, fake_bus):
    await component.replace_links(NOTE, [LINK])
    await a_preview(component, OTHER)

    assert await guard.sweep() == 2
    assert worker.workers().submitted == [LINK]


@pytest.mark.asyncio
async def test_the_watcher_keeps_sweeping_after_a_failure(component):
    sweeps = []
    component.orphaned = AsyncMock(side_effect=[RuntimeError("nope"), []])

    async def sleep(seconds):
        sweeps.append(seconds)
        if len(sweeps) == 2:
            raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        await guard.watch(sleep=sleep)

    assert sweeps == [3600.0, 3600.0]
    assert component.orphaned.await_count == 2

