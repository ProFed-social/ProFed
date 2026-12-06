# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio
import pytest
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch
from profed.components.link_previews import worker
from profed.components.link_previews.fetch import Fetched


LINK = "https://news.example/a"

NOW = datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc)


def a_card() -> dict:
    return {"version": "1.0", "type": "link", "title": "Ein Titel"}


def a_queue(*items):
    queue = asyncio.Queue()
    for item in items:
        queue.put_nowait(item)

    return queue


def fetching(result):
    return patch("profed.components.link_previews.worker.fetch.perform", AsyncMock(return_value=result))


def at(now):
    return patch("profed.components.link_previews.worker.datetime", **{"now.return_value": now})


def published(fake_bus, topic="link_previews"):
    return [(message["event_type"], message["payload"]) for message in fake_bus.topic(topic).published]


async def a_preview(component, cycle=0, next_due_at=NOW, failures=0, card=None, etag=None):
    await component.record_preview(LINK,
                                   "fetched",
                                   cycle,
                                   card,
                                   NOW - timedelta(days=1),
                                   NOW - timedelta(days=1),
                                   next_due_at,
                                   None,
                                   etag,
                                   None)
    component.previews[LINK]["failures"] = failures


def test_an_unclaimed_link_starts_at_the_first_attempt():
    assert worker.next_attempt(None, 0, NOW) == 0


def test_a_claim_of_an_older_cycle_does_not_block_the_next_one(component):
    assert worker.next_attempt({"cycle": 0, "attempt": 2, "claimed_at": NOW}, 1, NOW) == 0


def test_a_live_claim_of_the_same_cycle_blocks(component):
    assert worker.next_attempt({"cycle": 1, "attempt": 0, "claimed_at": NOW - timedelta(minutes=1)}, 1, NOW) is None


def test_an_expired_claim_is_taken_over_at_the_next_attempt(component):
    assert worker.next_attempt({"cycle": 1, "attempt": 0, "claimed_at": NOW - timedelta(hours=1)}, 1, NOW) == 1


def test_a_claim_of_a_later_cycle_blocks(component):
    assert worker.next_attempt({"cycle": 2, "attempt": 0, "claimed_at": NOW - timedelta(hours=1)}, 1, NOW) is None


@pytest.mark.asyncio
async def test_only_one_instance_wins_a_claim(component, fake_bus):
    assert await worker.claimed(LINK, 0, 0) is True
    assert await worker.claimed(LINK, 0, 0) is False
    assert await worker.claimed(LINK, 0, 1) is True
    assert published(fake_bus, "link_preview_resolution") == [("claimed", {"cycle": 0, "attempt": 0}),
                                                              ("claimed", {"cycle": 0, "attempt": 1})]


@pytest.mark.asyncio
async def test_a_card_is_published_as_fetched(component, fake_bus):
    with fetching(Fetched("read", card=a_card(), etag='"a"', content_hash="h")):
        await worker.check(LINK, None, NOW, 0)

    verb, payload = published(fake_bus)[0]
    assert verb == "fetched"
    assert (payload["card"], payload["cycle"], payload["failures"]) == (a_card(), 0, 0)
    assert payload["checked_at"] == NOW.isoformat()


@pytest.mark.asyncio
async def test_a_page_without_anything_to_show_becomes_a_tombstone(component, fake_bus):
    with fetching(Fetched("read", card=None, content_hash="h")):
        await worker.check(LINK, None, NOW, 0)

    assert published(fake_bus)[0][0] == "absent"


@pytest.mark.asyncio
async def test_a_missing_page_is_published_as_gone(component, fake_bus):
    with fetching(Fetched("gone")):
        await worker.check(LINK, None, NOW, 0)

    assert published(fake_bus)[0][0] == "gone"


@pytest.mark.asyncio
async def test_an_unmodified_page_is_published_as_unchanged(component, fake_bus):
    with fetching(Fetched("unchanged")):
        await worker.check(LINK, {"stable_since": NOW - timedelta(days=5), "etag": '"a"'}, NOW, 1)

    verb, payload = published(fake_bus)[0]
    assert verb == "unchanged"
    assert payload["stable_since"] == (NOW - timedelta(days=5)).isoformat()
    assert payload["etag"] == '"a"'


@pytest.mark.asyncio
async def test_a_failure_counts_up_and_keeps_the_card(component, fake_bus):
    with fetching(Fetched("failed")):
        await worker.check(LINK, {"stable_since": NOW, "failures": 1, "etag": '"a"'}, NOW, 1)

    verb, payload = published(fake_bus)[0]
    assert verb == "unreachable"
    assert payload["failures"] == 2
    assert payload["card"] is None
    assert payload["etag"] == '"a"'


@pytest.mark.asyncio
async def test_the_link_is_given_up_after_the_configured_failures(component, fake_bus):
    with fetching(Fetched("failed")):
        await worker.check(LINK, {"stable_since": NOW, "failures": 2}, NOW, 1)

    assert [verb for verb, _ in published(fake_bus)] == ["unreachable", "lost"]


@pytest.mark.asyncio
async def test_one_failure_short_of_the_limit_keeps_the_preview(component, fake_bus):
    with fetching(Fetched("failed")):
        await worker.check(LINK, {"stable_since": NOW, "failures": 1}, NOW, 1)

    assert [verb for verb, _ in published(fake_bus)] == ["unreachable"]


@pytest.mark.asyncio
async def test_an_unchanged_body_keeps_the_stability(component, fake_bus):
    with fetching(Fetched("read", card=a_card(), content_hash="h")):
        await worker.check(LINK, {"stable_since": NOW - timedelta(days=9), "content_hash": "h"}, NOW, 1)

    assert published(fake_bus)[0][1]["stable_since"] == (NOW - timedelta(days=9)).isoformat()


@pytest.mark.asyncio
async def test_a_changed_body_starts_the_stability_over(component, fake_bus):
    with fetching(Fetched("read", card=a_card(), content_hash="new")):
        await worker.check(LINK, {"stable_since": NOW - timedelta(days=9), "content_hash": "old"}, NOW, 1)

    assert published(fake_bus)[0][1]["stable_since"] == NOW.isoformat()


@pytest.mark.asyncio
async def test_an_unknown_link_is_claimed_for_the_first_cycle(component, fake_bus):
    with at(NOW), fetching(Fetched("read", card=a_card())):
        await worker.step(LINK, a_queue(LINK))

    assert published(fake_bus, "link_preview_resolution") == [("claimed", {"cycle": 0, "attempt": 0})]
    assert published(fake_bus)[0][0] == "fetched"


@pytest.mark.asyncio
async def test_a_link_that_is_not_due_is_left_alone(component, fake_bus):
    await a_preview(component, next_due_at=NOW + timedelta(hours=1))

    with at(NOW), fetching(Fetched("read", card=a_card())):
        await worker.step(LINK, a_queue(LINK))

    assert published(fake_bus, "link_preview_resolution") == []
    assert published(fake_bus) == []


@pytest.mark.asyncio
async def test_a_due_link_is_claimed_for_the_next_cycle(component, fake_bus):
    await a_preview(component, cycle=2, next_due_at=NOW)

    with at(NOW), fetching(Fetched("read", card=a_card())):
        await worker.step(LINK, a_queue(LINK))

    assert published(fake_bus, "link_preview_resolution") == [("claimed", {"cycle": 3, "attempt": 0})]
    assert published(fake_bus)[0][1]["cycle"] == 3


@pytest.mark.asyncio
async def test_a_link_another_instance_holds_is_not_fetched(component, fake_bus):
    await component.record_claim(LINK, 0, 0, NOW - timedelta(minutes=1))

    with at(NOW), fetching(Fetched("read", card=a_card())):
        await worker.step(LINK, a_queue(LINK))

    assert published(fake_bus) == []
    assert published(fake_bus, "link_preview_resolution") == []


@pytest.mark.asyncio
async def test_an_abandoned_claim_is_taken_over(component, fake_bus):
    await component.record_claim(LINK, 0, 0, NOW - timedelta(hours=1))

    with at(NOW), fetching(Fetched("read", card=a_card())):
        await worker.step(LINK, a_queue(LINK))

    assert published(fake_bus, "link_preview_resolution") == [("claimed", {"cycle": 0, "attempt": 1})]


@pytest.mark.asyncio
async def test_losing_the_claim_race_stops_the_fetch(component, fake_bus):
    perform = AsyncMock(return_value=Fetched("read", card=a_card()))

    with at(NOW), patch.object(worker, "claimed", AsyncMock(return_value=False)), \
         patch("profed.components.link_previews.worker.fetch.perform", perform):
        await worker.step(LINK, a_queue(LINK))

    assert perform.await_count == 0
    assert published(fake_bus) == []

