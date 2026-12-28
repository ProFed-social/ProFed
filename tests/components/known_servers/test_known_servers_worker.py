# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch
from profed.components.known_servers import worker
from profed.components.known_servers.fetch import NodeInfo


NOW = datetime(2026, 9, 13, 12, 0, tzinfo=timezone.utc)

HOST = "pleroma.test"


def _published(fake_bus):
    return [(message["event_type"], message["payload"]) for message in fake_bus.topic("known_servers").published]


def _rounds(fake_bus):
    return [(message["event_type"], message["payload"]["cycle"], message["payload"]["attempt"])
            for message in fake_bus.topic("known_server_resolution").published]


async def _record(component, etag=None, content_hash=None, stable_since=NOW - timedelta(days=1),
                  checked_at=NOW - timedelta(days=1)):
    await component.record_check(HOST, checked_at, stable_since, None, etag, content_hash)


async def _look(info, first_attempt_at=NOW, attempt=0):
    with patch.object(worker.fetch, "perform", AsyncMock(return_value=info)) as perform:
        return (await worker.look({"host": HOST, "attempt": attempt, "first_attempt_at": first_attempt_at}, NOW),
                perform.await_args.args)


async def _step(info):
    with patch.object(worker.fetch, "perform", AsyncMock(return_value=info)):
        await worker.step(HOST, asyncio.Queue())


async def test_a_read_document_is_published_with_its_features(component, fake_bus):
    await _look(NodeInfo("read", software="pleroma", features=["pleroma_emoji_reactions"], etag='"a"'))

    assert _published(fake_bus) == [("updated",
                                     {"software": "pleroma",
                                      "features": ["pleroma_emoji_reactions"],
                                      "checked_at": NOW.isoformat(),
                                      "stable_since": NOW.isoformat(),
                                      "last_modified": None,
                                      "etag": '"a"',
                                      "content_hash": None})]


async def test_an_unchanged_document_publishes_nothing_but_the_result(component, fake_bus):
    await _record(component, etag='"a"')

    outcome, _ = await _look(NodeInfo("unchanged"))

    assert (_published(fake_bus), outcome.state) == ([], "unchanged")


async def test_an_unchanged_document_is_asked_for_later_than_a_fresh_one(component, fake_bus):
    await _record(component, etag='"a"', stable_since=NOW - timedelta(days=60), checked_at=NOW - timedelta(days=40))

    unchanged, _ = await _look(NodeInfo("unchanged"))
    fresh, _ = await _look(NodeInfo("read", etag='"b"'))

    assert unchanged.next_due_at > NOW + timedelta(days=15)
    assert fresh.next_due_at == NOW + timedelta(days=1)


async def test_a_document_with_the_same_body_keeps_the_stability(component, fake_bus):
    await _record(component, content_hash="abc")

    await _look(NodeInfo("read", content_hash="abc"))

    assert _published(fake_bus)[0][1]["stable_since"] == (NOW - timedelta(days=1)).isoformat()


async def test_a_failure_publishes_nothing_and_keeps_what_was_known(component, fake_bus):
    await _record(component, etag='"a"')

    outcome, _ = await _look(NodeInfo("failed"))

    assert (_published(fake_bus), outcome.state) == ([], "failed")


async def test_the_pause_a_server_asks_for_is_passed_on(component, fake_bus):
    outcome, _ = await _look(NodeInfo("failed", retry_after="3600"))

    assert outcome.retry_after == "3600"


async def test_a_host_that_has_no_time_for_another_retry_is_given_up(component, fake_bus):
    await _look(NodeInfo("failed"), first_attempt_at=NOW - timedelta(hours=43), attempt=9)

    assert _published(fake_bus) == [("lost", {})]


async def test_a_host_is_not_given_up_while_it_still_has_time(component, fake_bus):
    await _look(NodeInfo("failed"), first_attempt_at=NOW - timedelta(hours=21), attempt=8)

    assert _published(fake_bus) == []


async def test_a_host_that_was_given_up_rests_for_a_day_however_stable_it_was(component, fake_bus):
    await _record(component, etag='"a"', stable_since=NOW - timedelta(days=365))

    outcome, _ = await _look(NodeInfo("failed"), first_attempt_at=NOW - timedelta(hours=43), attempt=9)

    assert outcome.next_due_at == NOW + timedelta(days=1)


async def test_a_host_that_answers_at_last_is_not_given_up(component, fake_bus):
    await _look(NodeInfo("not_found"), first_attempt_at=NOW - timedelta(days=3))

    assert _published(fake_bus) == []


async def test_what_is_known_about_the_host_goes_into_the_request(component, fake_bus):
    await _record(component, etag='"a"')

    _, [host, known] = await _look(NodeInfo("unchanged"))

    assert (host, known["etag"]) == (HOST, '"a"')


async def test_a_host_is_claimed_looked_at_and_reported(component, fake_bus):
    await component.remember_host(HOST)

    await _step(NodeInfo("read"))

    assert _rounds(fake_bus) == [("attempting", 0, 0), ("succeeded", 0, 0)]
    assert [message["object_id"] for message in fake_bus.topic("known_server_resolution").published] == [HOST, HOST]
    assert [verb for verb, _ in _published(fake_bus)] == ["updated"]


async def test_only_one_instance_wins_a_claim(component, fake_bus):
    await component.remember_host(HOST)

    await _step(NodeInfo("read"))
    await _step(NodeInfo("read"))

    assert len(_published(fake_bus)) == 1


async def test_a_host_that_was_given_up_is_not_claimed_any_more(component, fake_bus):
    await _step(NodeInfo("read"))

    assert (_rounds(fake_bus), _published(fake_bus)) == ([], [])

