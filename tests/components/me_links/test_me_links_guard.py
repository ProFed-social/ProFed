# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest
from datetime import datetime, timedelta, timezone
from profed.components.me_links import guard, worker


NOW = datetime(2026, 8, 30, 12, 0, tzinfo=timezone.utc)

CONFIG = {"min_wait": timedelta(days=1), "max_wait": timedelta(days=30), "ramp": timedelta(days=90), "lease": 300.0}

ACTOR = "https://p.test/users/alice"
PROFILE = "https://p.test/@alice"
LINK = "https://a.test/"


def _submitted():
    return worker.workers().submitted


def _published(fake_bus):
    return [(msg["event_type"], msg["object_id"]) for msg in fake_bus.topic("me_links").published]


async def _verified(component, still_listed=True):
    if still_listed:
        await component.replace_links(ACTOR, PROFILE, [LINK])

    await component.record_verification(ACTOR,
                                        LINK,
                                        "verified",
                                        NOW - timedelta(days=10),
                                        NOW - timedelta(days=10),
                                        None,
                                        None,
                                        None)


async def _claim(component, state, next_due_at, logged_at=None, link_url=LINK):
    await component.record_resolution(ACTOR, link_url, 0, 0, "attempting", logged_at or NOW - timedelta(days=1), None)

    if state != "attempting":
        await component.record_resolution(ACTOR,
                                          link_url,
                                          0,
                                          0,
                                          state,
                                          logged_at or NOW - timedelta(days=1),
                                          next_due_at)


@pytest.mark.asyncio
async def test_a_new_link_is_submitted(fake_bus, component):
    await component.replace_links(ACTOR, PROFILE, [LINK])

    assert await guard.submit_due(CONFIG, NOW) == 1
    assert _submitted() == [(ACTOR, LINK)]


@pytest.mark.asyncio
async def test_a_link_that_waits_for_its_turn_is_not_submitted_again(fake_bus, component):
    await _verified(component)
    await _claim(component, "succeeded", NOW + timedelta(days=1))

    assert await guard.submit_due(CONFIG, NOW) == 0


@pytest.mark.asyncio
async def test_a_due_link_is_submitted_for_a_new_check(fake_bus, component):
    await _verified(component)
    await _claim(component, "succeeded", NOW - timedelta(hours=1))

    assert await guard.submit_due(CONFIG, NOW) == 1
    assert _submitted() == [(ACTOR, LINK)]


@pytest.mark.asyncio
async def test_a_link_somebody_is_checking_is_left_alone(fake_bus, component):
    await _verified(component)
    await _claim(component, "attempting", None, logged_at=NOW - timedelta(seconds=10))

    assert await guard.submit_due(CONFIG, NOW) == 0


@pytest.mark.asyncio
async def test_a_check_nobody_finished_is_submitted_again(fake_bus, component):
    await _verified(component)
    await _claim(component, "attempting", None, logged_at=NOW - timedelta(hours=1))

    assert await guard.submit_due(CONFIG, NOW) == 1


@pytest.mark.asyncio
async def test_a_link_the_actor_dropped_is_deleted(fake_bus, component):
    await _verified(component, still_listed=False)

    assert await guard.forget_orphans() == 1
    assert _published(fake_bus) == [("deleted", f"{ACTOR}|{LINK}")]


@pytest.mark.asyncio
async def test_a_deleted_link_is_forgotten(fake_bus, component):
    await _verified(component, still_listed=False)

    await guard.forget_orphans()

    assert await component.verification(ACTOR, LINK) is None


@pytest.mark.asyncio
async def test_a_link_the_actor_still_lists_is_kept(fake_bus, component):
    await _verified(component)

    assert await guard.forget_orphans() == 0
    assert _published(fake_bus) == []


@pytest.mark.asyncio
async def test_a_sweep_covers_dropped_and_due_links(fake_bus, component):
    await component.replace_links(ACTOR, PROFILE, [LINK, "https://b.test/"])
    await component.record_verification(ACTOR,
                                        "https://c.test/",
                                        "verified",
                                        NOW - timedelta(days=10),
                                        NOW - timedelta(days=10),
                                        None,
                                        None,
                                        None)

    assert await guard.sweep(CONFIG) == 3


@pytest.mark.asyncio
async def test_a_submitted_link_carries_its_profile_url(fake_bus, component):
    await component.replace_links(ACTOR, PROFILE, [LINK])

    await guard.submit_due(CONFIG, NOW)

    assert worker.workers().items == [PROFILE]

