# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from profed.components.me_links import guard, worker


NOW = datetime(2026, 8, 30, 12, 0, tzinfo=timezone.utc)

ACTOR = "https://p.test/users/alice"
PROFILE = "https://p.test/@alice"
LINK = "https://a.test/"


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

    with patch.object(worker.workers, "submit") as submit:
        assert await guard.sweep() == 3

    assert [call.args[0] for call in submit.call_args_list] == [f"{ACTOR}|{LINK}", f"{ACTOR}|https://b.test/"]

