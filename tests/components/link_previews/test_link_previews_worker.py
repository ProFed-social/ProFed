# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio
import pytest
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch
from profed.components.link_previews import worker
from profed.components.link_previews.config import cfg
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


def a_claim(state, cycle=0, attempt=0, attempted_at=NOW, next_due_at=None, first_attempt_at=NOW) -> dict:
    return {"link_url": LINK,
            "cycle": cycle,
            "attempt": attempt,
            "state": state,
            "first_attempt_at": first_attempt_at,
            "attempted_at": attempted_at,
            "settled_at": None if state == "attempting" else attempted_at,
            "next_due_at": next_due_at}


def fetching(result):
    return patch("profed.components.link_previews.worker.fetch.perform", AsyncMock(return_value=result))


def at(now):
    return patch("profed.components.link_previews.worker.datetime", **{"now.return_value": now})


def published(fake_bus, topic="link_previews"):
    return [(message["event_type"], message["payload"]) for message in fake_bus.topic(topic).published]


def turns(fake_bus) -> list:
    return [payload["next_due_at"] for _, payload in published(fake_bus, "link_preview_resolution")]


async def a_preview(component, card=None, etag=None, stable_since=NOW - timedelta(days=1)):
    await component.record_preview(LINK, "fetched", card, NOW - timedelta(days=1), stable_since, None, etag, None)


async def a_recorded_claim(component, state, cycle=0, attempt=0, logged_at=NOW, next_due_at=None):
    await component.record_resolution(LINK, cycle, attempt, "attempting", logged_at, None)

    if state != "attempting":
        await component.record_resolution(LINK, cycle, attempt, state, logged_at, next_due_at)


def test_a_link_nobody_claimed_starts_the_first_round():
    assert worker.next_round(None, NOW) == (0, 0)


def test_a_claim_somebody_still_holds_blocks(component):
    assert worker.next_round(a_claim("attempting", attempted_at=NOW - timedelta(minutes=1)), NOW) is None


def test_a_claim_nobody_finished_is_taken_over_at_the_next_attempt(component):
    assert worker.next_round(a_claim("attempting", cycle=1, attempted_at=NOW - timedelta(hours=1)), NOW) == (1, 1)


def test_a_settled_round_that_waits_for_its_turn_blocks(component):
    assert worker.next_round(a_claim("succeeded", cycle=1, next_due_at=NOW + timedelta(seconds=1)), NOW) is None


def test_a_settled_round_whose_turn_has_come_opens_the_next(component):
    assert worker.next_round(a_claim("succeeded", cycle=1, next_due_at=NOW), NOW) == (2, 0)
    assert worker.next_round(a_claim("not_found", cycle=1, next_due_at=NOW), NOW) == (2, 0)
    assert worker.next_round(a_claim("tombstone", cycle=1, next_due_at=NOW), NOW) == (2, 0)


def test_a_round_without_a_turn_is_due_at_once(component):
    assert worker.next_round(a_claim("succeeded", cycle=1), NOW) == (2, 0)


def test_a_failure_is_retried_in_the_round_it_belongs_to(component):
    assert worker.next_round(a_claim("failed", cycle=1, attempt=2, next_due_at=NOW), NOW) == (1, 3)


def test_a_round_that_ran_out_of_time_starts_over(component):
    spent = a_claim("failed", cycle=1, attempt=9, next_due_at=NOW, first_attempt_at=NOW - timedelta(days=3))

    assert worker.next_round(spent, NOW) == (2, 0)


def test_the_round_of_a_claim_keeps_the_time_it_started(component):
    started = NOW - timedelta(hours=2)

    assert worker.started_at(a_claim("failed", cycle=1, first_attempt_at=started), 1, NOW) == started


def test_a_new_round_starts_its_own_clock(component):
    assert worker.started_at(a_claim("succeeded", cycle=1, first_attempt_at=NOW - timedelta(hours=2)), 2, NOW) == NOW
    assert worker.started_at(None, 0, NOW) == NOW


@pytest.mark.asyncio
async def test_only_one_instance_wins_a_claim(component, fake_bus):
    assert await worker.resolved("attempting", LINK, 0, 0) is True
    assert await worker.resolved("attempting", LINK, 0, 0) is False
    assert await worker.resolved("attempting", LINK, 0, 1) is True
    assert [verb for verb, _ in published(fake_bus, "link_preview_resolution")] == ["attempting", "attempting"]
    assert turns(fake_bus) == [None, None]


@pytest.mark.asyncio
async def test_a_card_is_published_as_fetched(component, fake_bus):
    with fetching(Fetched("read", card=a_card(), etag='"a"', content_hash="h")):
        await worker.check(LINK, None, NOW, 0, 0, NOW)

    verb, payload = published(fake_bus)[0]
    assert verb == "fetched"
    assert payload["card"] == a_card()
    assert payload["checked_at"] == NOW.isoformat()
    assert set(payload) == {"checked_at", "stable_since", "card", "last_modified", "etag", "content_hash"}


@pytest.mark.asyncio
async def test_a_fresh_card_is_due_after_the_minimum_wait(component, fake_bus):
    with fetching(Fetched("read", card=a_card())):
        await worker.check(LINK, None, NOW, 0, 0, NOW)

    assert turns(fake_bus) == [(NOW + timedelta(hours=1)).isoformat()]


@pytest.mark.asyncio
async def test_a_card_of_a_page_that_has_not_changed_for_long_is_due_later(component, fake_bus):
    known = {"stable_since": NOW - timedelta(days=90), "content_hash": "h"}

    with fetching(Fetched("read", card=a_card(), content_hash="h")):
        await worker.check(LINK, known, NOW, 0, 0, NOW)

    assert turns(fake_bus)[0] > (NOW + timedelta(days=7)).isoformat()


@pytest.mark.asyncio
async def test_a_page_without_anything_to_show_becomes_a_tombstone(component, fake_bus):
    with fetching(Fetched("read", card=None, content_hash="h")):
        await worker.check(LINK, None, NOW, 0, 0, NOW)

    assert published(fake_bus)[0][0] == "absent"
    assert turns(fake_bus) == [(NOW + timedelta(days=1)).isoformat()]


@pytest.mark.asyncio
async def test_a_missing_page_is_published_as_gone_and_outlives_a_card(component, fake_bus):
    with fetching(Fetched("tombstone")):
        await worker.check(LINK, None, NOW, 0, 0, NOW)

    assert published(fake_bus)[0][0] == "gone"
    assert turns(fake_bus) == [(NOW + timedelta(days=1)).isoformat()]


@pytest.mark.asyncio
async def test_a_page_that_is_not_there_is_reported_as_not_found(component, fake_bus):
    with fetching(Fetched("not_found")):
        await worker.check(LINK, None, NOW, 2, 1, NOW)

    verb, payload = published(fake_bus, "link_preview_resolution")[0]
    assert verb == "not_found"
    assert (payload["cycle"], payload["attempt"]) == (2, 1)


@pytest.mark.asyncio
async def test_a_page_that_is_gone_is_reported_as_a_tombstone(component, fake_bus):
    with fetching(Fetched("tombstone")):
        await worker.check(LINK, None, NOW, 0, 0, NOW)

    assert published(fake_bus, "link_preview_resolution")[0][0] == "tombstone"


@pytest.mark.asyncio
async def test_an_unmodified_page_publishes_nothing_but_the_result(component, fake_bus):
    with fetching(Fetched("unchanged")):
        await worker.check(LINK, {"stable_since": NOW - timedelta(days=5), "etag": '"a"'}, NOW, 1, 0, NOW)

    assert published(fake_bus) == []
    assert published(fake_bus, "link_preview_resolution")[0][0] == "succeeded"


@pytest.mark.asyncio
async def test_an_unmodified_page_is_still_looked_at_later_than_a_fresh_one(component, fake_bus):
    with fetching(Fetched("unchanged")):
        await worker.check(LINK, {"stable_since": NOW - timedelta(days=90), "etag": '"a"'}, NOW, 1, 0, NOW)

    assert turns(fake_bus)[0] > (NOW + timedelta(days=7)).isoformat()


@pytest.mark.asyncio
async def test_the_next_turn_is_counted_from_the_look_not_from_the_last_content_event(component, fake_bus):
    known = {"checked_at": NOW - timedelta(days=40), "stable_since": NOW - timedelta(days=90), "etag": '"a"'}

    with fetching(Fetched("unchanged")):
        await worker.check(LINK, known, NOW, 1, 0, NOW)

    assert turns(fake_bus)[0] > NOW.isoformat()


@pytest.mark.asyncio
async def test_a_failure_publishes_nothing_and_keeps_the_card(component, fake_bus):
    with fetching(Fetched("failed")):
        await worker.check(LINK, {"stable_since": NOW, "card": a_card(), "etag": '"a"'}, NOW, 1, 0, NOW)

    assert published(fake_bus) == []
    assert published(fake_bus, "link_preview_resolution")[0][0] == "failed"


@pytest.mark.asyncio
async def test_a_failure_is_retried_after_the_shared_initial_wait(component, fake_bus):
    with fetching(Fetched("failed")):
        await worker.check(LINK, None, NOW, 1, 0, NOW)

    assert turns(fake_bus) == [(NOW + timedelta(minutes=5)).isoformat()]


@pytest.mark.asyncio
async def test_a_later_attempt_waits_longer(component, fake_bus):
    with fetching(Fetched("failed")):
        await worker.check(LINK, None, NOW, 1, 1, NOW)
        await worker.check(LINK, None, NOW, 1, 4, NOW)

    assert turns(fake_bus) == [(NOW + timedelta(minutes=10)).isoformat(), (NOW + timedelta(minutes=80)).isoformat()]


@pytest.mark.asyncio
async def test_a_server_that_asks_for_a_pause_gets_it(component, fake_bus):
    with fetching(Fetched("failed", retry_after="3600")):
        await worker.check(LINK, None, NOW, 1, 0, NOW)

    assert turns(fake_bus) == [(NOW + timedelta(hours=1)).isoformat()]


@pytest.mark.asyncio
async def test_a_server_that_asks_for_less_than_our_backoff_waits_our_backoff(component, fake_bus):
    with fetching(Fetched("failed", retry_after="5")):
        await worker.check(LINK, None, NOW, 1, 0, NOW)

    assert turns(fake_bus) == [(NOW + timedelta(minutes=5)).isoformat()]


@pytest.mark.asyncio
async def test_a_pause_a_server_asks_for_is_capped(component, fake_bus):
    with patch.dict(cfg, {"max_retry": 1800}), fetching(Fetched("failed", retry_after="999999")):
        await worker.check(LINK, None, NOW, 1, 0, NOW)

    assert turns(fake_bus) == [(NOW + timedelta(minutes=30)).isoformat()]


@pytest.mark.asyncio
async def test_a_failure_waits_at_most_the_configured_maximum(component, fake_bus):
    with patch.dict(cfg, {"max_retry": 1800}), fetching(Fetched("failed")):
        await worker.check(LINK, None, NOW, 1, 9, NOW)

    assert turns(fake_bus) == [(NOW + timedelta(minutes=30)).isoformat()]


@pytest.mark.asyncio
async def test_a_link_that_has_failed_for_too_long_is_left_for_a_day(component, fake_bus):
    with fetching(Fetched("failed")):
        await worker.check(LINK, None, NOW, 1, 7, NOW - timedelta(days=3))

    assert published(fake_bus) == []
    assert turns(fake_bus) == [(NOW + timedelta(days=1)).isoformat()]


@pytest.mark.asyncio
async def test_everything_else_is_reported_as_succeeded(component, fake_bus):
    with fetching(Fetched("unchanged")):
        await worker.check(LINK, {"stable_since": NOW, "etag": '"a"'}, NOW, 0, 0, NOW)

    assert published(fake_bus, "link_preview_resolution")[0][0] == "succeeded"


@pytest.mark.asyncio
async def test_the_card_is_published_before_the_result_of_the_attempt(component, fake_bus):
    order = []

    with fetching(Fetched("read", card=a_card())), \
         patch.object(worker, "publish", AsyncMock(side_effect=lambda *a: order.append("content"))), \
         patch.object(worker, "resolved", AsyncMock(side_effect=lambda *a: order.append("result"))):
        await worker.check(LINK, None, NOW, 0, 0, NOW)

    assert order == ["content", "result"]


@pytest.mark.asyncio
async def test_an_unchanged_body_keeps_the_stability(component, fake_bus):
    with fetching(Fetched("read", card=a_card(), content_hash="h")):
        await worker.check(LINK, {"stable_since": NOW - timedelta(days=9), "content_hash": "h"}, NOW, 1, 0, NOW)

    assert published(fake_bus)[0][1]["stable_since"] == (NOW - timedelta(days=9)).isoformat()


@pytest.mark.asyncio
async def test_a_changed_body_starts_the_stability_over(component, fake_bus):
    with fetching(Fetched("read", card=a_card(), content_hash="new")):
        await worker.check(LINK, {"stable_since": NOW - timedelta(days=9), "content_hash": "old"}, NOW, 1, 0, NOW)

    assert published(fake_bus)[0][1]["stable_since"] == NOW.isoformat()


@pytest.mark.asyncio
async def test_an_unknown_link_is_claimed_for_the_first_cycle(component, fake_bus):
    with at(NOW), fetching(Fetched("read", card=a_card())):
        await worker.step(LINK, a_queue(LINK))

    assert [(verb, payload["cycle"], payload["attempt"])
            for verb, payload in published(fake_bus, "link_preview_resolution")] == [("attempting", 0, 0),
                                                                                     ("succeeded", 0, 0)]
    assert published(fake_bus)[0][0] == "fetched"


@pytest.mark.asyncio
async def test_a_link_that_is_not_due_is_left_alone(component, fake_bus):
    await a_recorded_claim(component, "succeeded", next_due_at=NOW + timedelta(hours=1))

    with at(NOW), fetching(Fetched("read", card=a_card())):
        await worker.step(LINK, a_queue(LINK))

    assert published(fake_bus, "link_preview_resolution") == []
    assert published(fake_bus) == []


@pytest.mark.asyncio
async def test_a_due_link_is_claimed_for_the_next_cycle(component, fake_bus):
    await a_recorded_claim(component, "succeeded", cycle=2, next_due_at=NOW)

    with at(NOW), fetching(Fetched("read", card=a_card())):
        await worker.step(LINK, a_queue(LINK))

    assert [(verb, payload["cycle"], payload["attempt"])
            for verb, payload in published(fake_bus, "link_preview_resolution")] == [("attempting", 3, 0),
                                                                                     ("succeeded", 3, 0)]


@pytest.mark.asyncio
async def test_what_is_known_about_the_link_goes_into_the_request(component, fake_bus):
    await a_preview(component, card=a_card(), etag='"a"')
    perform = AsyncMock(return_value=Fetched("unchanged"))

    with at(NOW), patch("profed.components.link_previews.worker.fetch.perform", perform):
        await worker.step(LINK, a_queue(LINK))

    assert perform.await_args.args[1]["etag"] == '"a"'


@pytest.mark.asyncio
async def test_a_link_another_instance_holds_is_not_fetched(component, fake_bus):
    await a_recorded_claim(component, "attempting", logged_at=NOW - timedelta(minutes=1))

    with at(NOW), fetching(Fetched("read", card=a_card())):
        await worker.step(LINK, a_queue(LINK))

    assert published(fake_bus) == []
    assert published(fake_bus, "link_preview_resolution") == []


@pytest.mark.asyncio
async def test_an_abandoned_claim_is_taken_over(component, fake_bus):
    await a_recorded_claim(component, "attempting", logged_at=NOW - timedelta(hours=1))

    with at(NOW), fetching(Fetched("read", card=a_card())):
        await worker.step(LINK, a_queue(LINK))

    assert [(verb, payload["cycle"], payload["attempt"])
            for verb, payload in published(fake_bus, "link_preview_resolution")] == [("attempting", 0, 1),
                                                                                     ("succeeded", 0, 1)]


@pytest.mark.asyncio
async def test_losing_the_claim_race_stops_the_fetch(component, fake_bus):
    perform = AsyncMock(return_value=Fetched("read", card=a_card()))

    with at(NOW), patch.object(worker, "resolved", AsyncMock(return_value=False)), \
         patch("profed.components.link_previews.worker.fetch.perform", perform):
        await worker.step(LINK, a_queue(LINK))

    assert perform.await_count == 0
    assert published(fake_bus) == []


@pytest.mark.asyncio
async def test_the_claim_waits_its_own_moment_before_it_is_written(fake_bus):
    seen = []

    async def _spread():
        seen.append(len(fake_bus.topic("link_preview_resolution").published))

    with patch.object(worker, "claim_spread", _spread):
        assert await worker.resolved("attempting", LINK, 0, 0)

    assert seen == [0]


@pytest.mark.asyncio
async def test_a_result_does_not_wait(fake_bus):
    seen = []

    async def _spread():
        seen.append("spread")

    with patch.object(worker, "claim_spread", _spread):
        await worker.resolved("succeeded", LINK, 0, 0)

    assert seen == []

