# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio
import pytest
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch
from profed.components.known_servers import worker
from profed.components.known_servers.fetch import NodeInfo


NOW = datetime(2026, 9, 13, 12, 0, tzinfo=timezone.utc)

HOST = "pleroma.test"


def _queue(*items):
    queue = asyncio.Queue()
    for item in items:
        queue.put_nowait(item)
    return queue


def _a_claim(state, cycle=0, attempt=0, attempted_at=NOW, next_due_at=None, first_attempt_at=NOW) -> dict:
    return {"host": HOST,
            "cycle": cycle,
            "attempt": attempt,
            "state": state,
            "first_attempt_at": first_attempt_at,
            "attempted_at": attempted_at,
            "settled_at": None if state == "attempting" else attempted_at,
            "next_due_at": next_due_at}


def _fetching(info):
    return patch("profed.components.known_servers.worker.fetch.perform", AsyncMock(return_value=info))


def _at(now):
    return patch("profed.components.known_servers.worker.datetime", **{"now.return_value": now})


def _published(fake_bus):
    return [(message["event_type"], message["payload"]) for message in fake_bus.topic("known_servers").published]


def _rounds(fake_bus):
    return [(message["event_type"], message["payload"]["cycle"], message["payload"]["attempt"])
            for message in fake_bus.topic("known_server_resolution").published]


def _turns(fake_bus):
    return [message["payload"]["next_due_at"] for message in fake_bus.topic("known_server_resolution").published]


async def _record(component, etag=None, content_hash=None, stable_since=NOW - timedelta(days=1),
                  checked_at=NOW - timedelta(days=1)):
    await component.record_check(HOST, checked_at, stable_since, None, etag, content_hash)


async def _recorded_claim(component, state, cycle=0, attempt=0, logged_at=NOW, next_due_at=None):
    await component.record_resolution(HOST, cycle, attempt, "attempting", logged_at, None)

    if state != "attempting":
        await component.record_resolution(HOST, cycle, attempt, state, logged_at, next_due_at)


async def _check(component, info, now=NOW, cycle=0, attempt=0, first_attempt_at=NOW):
    with _fetching(info):
        await worker.check(HOST, await component.check_of(HOST), now, cycle, attempt, first_attempt_at)


@pytest.mark.asyncio
async def test_a_read_document_is_published_with_its_features(component, fake_bus):
    await _check(component, NodeInfo("read", software="pleroma", features=["pleroma_emoji_reactions"], etag='"a"'))

    verb, payload = _published(fake_bus)[0]
    assert verb == "updated"
    assert payload["software"] == "pleroma"
    assert payload["features"] == ["pleroma_emoji_reactions"]
    assert "failures" not in payload


@pytest.mark.asyncio
async def test_an_unchanged_document_publishes_nothing_but_the_result(component, fake_bus):
    await _record(component, etag='"a"')

    await _check(component, NodeInfo("unchanged"))

    assert _published(fake_bus) == []
    assert _rounds(fake_bus) == [("succeeded", 0, 0)]


@pytest.mark.asyncio
async def test_an_unchanged_document_is_still_asked_for_later_than_a_fresh_one(component, fake_bus):
    await _record(component, etag='"a"', stable_since=NOW - timedelta(days=60))

    await _check(component, NodeInfo("unchanged"))

    assert _turns(fake_bus)[0] > (NOW + timedelta(days=15)).isoformat()


@pytest.mark.asyncio
async def test_the_next_turn_is_counted_from_the_look_not_from_the_last_document(component, fake_bus):
    await _record(component, etag='"a"', stable_since=NOW - timedelta(days=60), checked_at=NOW - timedelta(days=40))

    await _check(component, NodeInfo("unchanged"))

    assert _turns(fake_bus)[0] > NOW.isoformat()


@pytest.mark.asyncio
async def test_a_document_with_the_same_body_keeps_the_stability(component, fake_bus):
    await _record(component, content_hash="abc")

    await _check(component, NodeInfo("read", content_hash="abc"))

    assert _published(fake_bus)[0][1]["stable_since"] == (NOW - timedelta(days=1)).isoformat()


@pytest.mark.asyncio
async def test_a_changed_document_restarts_the_stability(component, fake_bus):
    await _record(component, content_hash="abc")

    await _check(component, NodeInfo("read", content_hash="def"))

    assert _published(fake_bus)[0][1]["stable_since"] == NOW.isoformat()


@pytest.mark.asyncio
async def test_a_failure_publishes_nothing_and_keeps_what_was_known(component, fake_bus):
    await _record(component, etag='"a"')

    await _check(component, NodeInfo("failed"))

    assert _published(fake_bus) == []
    assert _rounds(fake_bus) == [("failed", 0, 0)]


@pytest.mark.asyncio
async def test_a_failure_is_retried_after_the_shared_initial_wait(component, fake_bus):
    await _check(component, NodeInfo("failed"))

    assert _turns(fake_bus) == [(NOW + timedelta(minutes=5)).isoformat()]


@pytest.mark.asyncio
async def test_a_server_that_asks_for_a_pause_gets_it(component, fake_bus):
    await _check(component, NodeInfo("failed", retry_after="3600"))

    assert _turns(fake_bus) == [(NOW + timedelta(hours=1)).isoformat()]


@pytest.mark.asyncio
async def test_a_later_attempt_waits_longer(component, fake_bus):
    await _check(component, NodeInfo("failed"), attempt=1)
    await _check(component, NodeInfo("failed"), attempt=4)

    assert _turns(fake_bus) == [(NOW + timedelta(minutes=10)).isoformat(), (NOW + timedelta(minutes=80)).isoformat()]


@pytest.mark.asyncio
async def test_a_host_that_has_failed_for_too_long_is_given_up(component, fake_bus):
    await _check(component, NodeInfo("failed"), attempt=7, first_attempt_at=NOW - timedelta(days=3))

    assert [verb for verb, _ in _published(fake_bus)] == ["lost"]
    assert _rounds(fake_bus) == [("failed", 0, 7)]


@pytest.mark.asyncio
async def test_a_host_is_not_given_up_while_it_still_has_time(component, fake_bus):
    await _check(component, NodeInfo("failed"), attempt=7, first_attempt_at=NOW - timedelta(hours=2))

    assert _published(fake_bus) == []


@pytest.mark.asyncio
async def test_the_document_is_published_before_the_result_of_the_attempt(component, fake_bus):
    order = []

    with patch.object(worker, "publish", AsyncMock(side_effect=lambda *a: order.append("content"))), \
         patch.object(worker, "resolved", AsyncMock(side_effect=lambda *a: order.append("result"))):
        await _check(component, NodeInfo("read"))

    assert order == ["content", "result"]


def test_a_host_nobody_claimed_starts_the_first_round(component):
    assert worker.next_round(None, NOW) == (0, 0)


def test_a_claim_somebody_still_holds_blocks(component):
    assert worker.next_round(_a_claim("attempting", attempted_at=NOW - timedelta(minutes=1)), NOW) is None


def test_a_claim_nobody_finished_is_taken_over_at_the_next_attempt(component):
    assert worker.next_round(_a_claim("attempting", cycle=1, attempted_at=NOW - timedelta(hours=1)), NOW) == (1, 1)


def test_a_settled_round_that_waits_for_its_turn_blocks(component):
    assert worker.next_round(_a_claim("succeeded", cycle=1, next_due_at=NOW + timedelta(seconds=1)), NOW) is None


def test_a_settled_round_whose_turn_has_come_opens_the_next(component):
    assert worker.next_round(_a_claim("succeeded", cycle=1, next_due_at=NOW), NOW) == (2, 0)


def test_a_failure_is_retried_in_the_round_it_belongs_to(component):
    assert worker.next_round(_a_claim("failed", cycle=1, attempt=2, next_due_at=NOW), NOW) == (1, 3)


def test_a_round_that_ran_out_of_time_starts_over(component):
    spent = _a_claim("failed", cycle=1, attempt=9, next_due_at=NOW, first_attempt_at=NOW - timedelta(days=3))

    assert worker.next_round(spent, NOW) == (2, 0)


def test_the_round_of_a_claim_keeps_the_time_it_started(component):
    started = NOW - timedelta(hours=2)

    assert worker.started_at(_a_claim("failed", cycle=1, first_attempt_at=started), 1, NOW) == started


def test_a_new_round_starts_its_own_clock(component):
    assert worker.started_at(_a_claim("succeeded", cycle=1, first_attempt_at=NOW - timedelta(hours=2)), 2, NOW) == NOW
    assert worker.started_at(None, 0, NOW) == NOW


@pytest.mark.asyncio
async def test_only_one_instance_wins_a_claim(component, fake_bus):
    assert await worker.resolved("attempting", HOST, 0, 0) is True
    assert await worker.resolved("attempting", HOST, 0, 0) is False
    assert await worker.resolved("attempting", HOST, 0, 1) is True
    assert _rounds(fake_bus) == [("attempting", 0, 0), ("attempting", 0, 1)]


@pytest.mark.asyncio
async def test_an_unknown_host_is_claimed_before_it_is_checked(component, fake_bus):
    with _at(NOW), _fetching(NodeInfo("read")):
        await worker.step(HOST, _queue(HOST))

    assert _rounds(fake_bus) == [("attempting", 0, 0), ("succeeded", 0, 0)]
    assert [verb for verb, _ in _published(fake_bus)] == ["updated"]


@pytest.mark.asyncio
async def test_a_host_that_is_not_due_is_left_alone(component, fake_bus):
    await _recorded_claim(component, "succeeded", next_due_at=NOW + timedelta(days=1))

    with _at(NOW), _fetching(NodeInfo("read")):
        assert await worker.step(HOST, _queue(HOST)) is None

    assert _published(fake_bus) == []
    assert _rounds(fake_bus) == []


@pytest.mark.asyncio
async def test_a_due_host_is_claimed_for_the_next_cycle(component, fake_bus):
    await _recorded_claim(component, "succeeded", cycle=3, next_due_at=NOW - timedelta(days=1))

    with _at(NOW), _fetching(NodeInfo("read")):
        await worker.step(HOST, _queue(HOST))

    assert _rounds(fake_bus) == [("attempting", 4, 0), ("succeeded", 4, 0)]


@pytest.mark.asyncio
async def test_a_host_another_instance_holds_is_not_checked(component, fake_bus):
    await _recorded_claim(component, "attempting", logged_at=NOW - timedelta(minutes=1))

    with _at(NOW), _fetching(NodeInfo("read")):
        await worker.step(HOST, _queue(HOST))

    assert _published(fake_bus) == []
    assert _rounds(fake_bus) == []


@pytest.mark.asyncio
async def test_an_abandoned_claim_is_taken_over(component, fake_bus):
    await _recorded_claim(component, "attempting", logged_at=NOW - timedelta(hours=1))

    with _at(NOW), _fetching(NodeInfo("read")):
        await worker.step(HOST, _queue(HOST))

    assert _rounds(fake_bus) == [("attempting", 0, 1), ("succeeded", 0, 1)]


@pytest.mark.asyncio
async def test_what_is_known_about_the_host_goes_into_the_request(component, fake_bus):
    await _record(component, etag='"a"')
    perform = AsyncMock(return_value=NodeInfo("unchanged"))

    with _at(NOW), patch("profed.components.known_servers.worker.fetch.perform", perform):
        await worker.step(HOST, _queue(HOST))

    assert perform.await_args.args[1]["etag"] == '"a"'


@pytest.mark.asyncio
async def test_losing_the_claim_race_stops_the_check(component, fake_bus):
    perform = AsyncMock(return_value=NodeInfo("read"))

    with _at(NOW), patch.object(worker, "resolved", AsyncMock(return_value=False)), \
         patch("profed.components.known_servers.worker.fetch.perform", perform):
        await worker.step(HOST, _queue(HOST))

    assert perform.await_count == 0
    assert _published(fake_bus) == []


@pytest.mark.asyncio
async def test_the_claim_waits_its_own_moment_before_it_is_written(fake_bus):
    seen = []

    async def _spread():
        seen.append(len(fake_bus.topic("known_server_resolution").published))

    with patch.object(worker, "claim_spread", _spread):
        assert await worker.resolved("attempting", HOST, 0, 0)

    assert seen == [0]

