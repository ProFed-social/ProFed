# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch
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


@pytest.mark.asyncio
async def test_a_preview_nobody_links_any_more_is_deleted(component, fake_bus):
    await a_preview(component, LINK)

    assert await guard.forget_orphans() == 1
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

    with patch.object(worker.workers, "submit") as submit:
        assert await guard.sweep() == 2

    submit.assert_called_once_with(LINK, LINK)

