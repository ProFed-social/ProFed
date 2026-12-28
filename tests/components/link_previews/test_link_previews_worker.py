# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio
import pytest
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch
from profed.components.link_previews import worker
from profed.components.link_previews.fetch import Fetched


NOTE = "https://remote.example/notes/7"

LINK = "https://news.example/a"

NOW = datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc)


def a_card() -> dict:
    return {"version": "1.0", "type": "link", "title": "Ein Titel"}


def published(fake_bus, topic="link_previews"):
    return [(message["event_type"], message["payload"]) for message in fake_bus.topic(topic).published]


def rounds(fake_bus) -> list:
    return [(verb, payload["cycle"], payload["attempt"])
            for verb, payload in published(fake_bus, "link_preview_resolution")]


async def a_preview(component, card=None, etag=None, content_hash=None, stable_since=NOW - timedelta(days=1),
                    checked_at=NOW - timedelta(days=1)):
    await component.record_preview(LINK, "fetched", card, checked_at, stable_since, None, etag, content_hash)


async def looked(result):
    with patch.object(worker.fetch, "perform", AsyncMock(return_value=result)) as perform:
        return await worker.look({"link_url": LINK}, NOW), perform.await_args.args


async def step(result):
    with patch.object(worker.fetch, "perform", AsyncMock(return_value=result)):
        await worker.step(LINK, asyncio.Queue())


async def test_a_card_is_published_as_fetched(component, fake_bus):
    await looked(Fetched("read", card=a_card(), etag='"a"', content_hash="h"))

    assert published(fake_bus) == [("fetched",
                                    {"card": a_card(),
                                     "checked_at": NOW.isoformat(),
                                     "stable_since": NOW.isoformat(),
                                     "last_modified": None,
                                     "etag": '"a"',
                                     "content_hash": "h"})]


async def test_a_fresh_card_is_due_after_the_minimum_wait(component, fake_bus):
    outcome, _ = await looked(Fetched("read", card=a_card()))

    assert outcome.next_due_at == NOW + timedelta(hours=1)


async def test_a_card_of_a_page_that_has_not_changed_for_long_is_due_later(component, fake_bus):
    await a_preview(component, content_hash="h", stable_since=NOW - timedelta(days=90))

    outcome, _ = await looked(Fetched("read", card=a_card(), content_hash="h"))

    assert outcome.next_due_at > NOW + timedelta(days=7)


@pytest.mark.parametrize("result, verb", [(Fetched("read", card=None, content_hash="h"), "absent"),
                                          (Fetched("not_found"), "gone"),
                                          (Fetched("tombstone"), "gone")])
async def test_a_page_without_anything_to_show_is_left_for_a_day(component, fake_bus, result, verb):
    outcome, _ = await looked(result)

    assert [published_verb for published_verb, _ in published(fake_bus)] == [verb]
    assert outcome.next_due_at == NOW + timedelta(days=1)


@pytest.mark.parametrize("state", ["read", "unchanged", "failed", "not_found", "tombstone"])
async def test_a_look_says_what_became_of_it(component, fake_bus, state):
    outcome, _ = await looked(Fetched(state))

    assert outcome.state == state


async def test_an_unmodified_page_publishes_nothing_and_is_due_later_than_a_fresh_one(component, fake_bus):
    await a_preview(component, etag='"a"', stable_since=NOW - timedelta(days=90), checked_at=NOW - timedelta(days=40))

    outcome, _ = await looked(Fetched("unchanged"))

    assert published(fake_bus) == []
    assert outcome.next_due_at > NOW + timedelta(days=7)


async def test_a_failure_publishes_nothing_and_keeps_the_card(component, fake_bus):
    await a_preview(component, card=a_card(), etag='"a"')

    await looked(Fetched("failed"))

    assert published(fake_bus) == []


async def test_a_link_that_has_failed_for_too_long_is_left_for_a_day(component, fake_bus):
    outcome, _ = await looked(Fetched("failed"))

    assert outcome.next_due_at == NOW + timedelta(days=1)


async def test_the_pause_a_server_asks_for_is_passed_on(component, fake_bus):
    outcome, _ = await looked(Fetched("failed", retry_after="3600"))

    assert outcome.retry_after == "3600"


async def test_an_unchanged_body_keeps_the_stability(component, fake_bus):
    await a_preview(component, content_hash="h", stable_since=NOW - timedelta(days=9))

    await looked(Fetched("read", card=a_card(), content_hash="h"))

    assert published(fake_bus)[0][1]["stable_since"] == (NOW - timedelta(days=9)).isoformat()


async def test_what_is_known_about_the_link_goes_into_the_request(component, fake_bus):
    await a_preview(component, card=a_card(), etag='"a"')

    _, [link_url, known] = await looked(Fetched("unchanged"))

    assert (link_url, known["etag"]) == (LINK, '"a"')


async def test_a_link_is_claimed_looked_at_and_reported(component, fake_bus):
    await component.replace_links(NOTE, [LINK])

    await step(Fetched("read", card=a_card()))

    assert rounds(fake_bus) == [("attempting", 0, 0), ("succeeded", 0, 0)]
    assert [message["object_id"] for message in fake_bus.topic("link_preview_resolution").published] == [LINK, LINK]
    assert [verb for verb, _ in published(fake_bus)] == ["fetched"]


async def test_only_one_instance_wins_a_claim(component, fake_bus):
    await component.replace_links(NOTE, [LINK])

    await step(Fetched("read", card=a_card()))
    await step(Fetched("read", card=a_card()))

    assert len(published(fake_bus)) == 1


async def test_a_link_nobody_posts_any_more_is_not_claimed(component, fake_bus):
    await step(Fetched("read", card=a_card()))

    assert (rounds(fake_bus), published(fake_bus)) == ([], [])

