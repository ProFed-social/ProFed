# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio
import pytest
from unittest.mock import patch
from profed.core import workers as workers_module
from profed.core.workers import KeyedWorkers


async def _noop_sleep(seconds=None):
    await asyncio.sleep(0)


async def _settle(rounds=50):
    for _ in range(rounds):
        await asyncio.sleep(0)


def _recorder(seen, busy_while=0):
    async def step(key, queue):
        seen.append(key)
        if not queue.empty():
            queue.get_nowait()
            return 0.0
        return 0.0 if len(seen) <= busy_while else None

    return step


@pytest.mark.asyncio
async def test_nothing_runs_before_start():
    seen = []
    workers = KeyedWorkers(_recorder(seen), sleep=_noop_sleep)

    workers.submit("a", "item")
    await _settle()

    assert seen == []


@pytest.mark.asyncio
async def test_a_submitted_item_reaches_the_step():
    seen = []
    workers = KeyedWorkers(_recorder(seen), sleep=_noop_sleep)
    workers.start()

    workers.submit("a", "item")
    await _settle()
    await workers.stop()

    assert "a" in seen


@pytest.mark.asyncio
async def test_the_item_arrives_in_the_queue_of_its_key():
    received = []

    async def step(key, queue):
        while not queue.empty():
            received.append((key, queue.get_nowait()))
        return bool(received)

    workers = KeyedWorkers(step, sleep=_noop_sleep)
    workers.start()

    workers.submit("a", "first")
    workers.submit("b", "second")
    await _settle()
    await workers.stop()

    assert sorted(received) == [("a", "first"), ("b", "second")]


@pytest.mark.asyncio
async def test_every_key_gets_its_own_task():
    workers = KeyedWorkers(_recorder([]), sleep=_noop_sleep)
    workers.start()

    workers.submit("a")
    workers.submit("b")

    assert set(workers._tasks) == {"a", "b"}
    await workers.stop()


@pytest.mark.asyncio
async def test_a_second_submit_does_not_spawn_a_second_task():
    workers = KeyedWorkers(_recorder([]), sleep=_noop_sleep)
    workers.start()

    workers.submit("a")
    first = workers._tasks["a"]
    workers.submit("a")

    assert workers._tasks["a"] is first
    await workers.stop()


@pytest.mark.asyncio
async def test_an_idle_worker_gives_up_its_task():
    workers = KeyedWorkers(_recorder([]), idle_limit=2, sleep=_noop_sleep)
    workers.start()

    workers.submit("a")
    await _settle()

    assert "a" not in workers._tasks


@pytest.mark.asyncio
async def test_a_worker_that_finds_work_again_keeps_running():
    calls = []

    async def step(key, queue):
        calls.append(key)
        return None if len(calls) == 2 else 0.0

    workers = KeyedWorkers(step, idle_limit=1, sleep=_noop_sleep)
    workers.start()

    workers.submit("a")
    await _settle(10)

    assert len(calls) > 3
    await workers.stop()


@pytest.mark.asyncio
async def test_start_spawns_a_task_for_every_known_key():
    workers = KeyedWorkers(_recorder([]), sleep=_noop_sleep)

    workers.start(["a", "b"])

    assert set(workers._tasks) == {"a", "b"}
    await workers.stop()


@pytest.mark.asyncio
async def test_a_failing_step_does_not_kill_the_worker():
    calls = []

    async def step(key, queue):
        calls.append(key)
        raise RuntimeError("boom")

    workers = KeyedWorkers(step, idle_limit=2, sleep=_noop_sleep)
    workers.start()

    workers.submit("a")
    await _settle(10)

    assert len(calls) > 2
    await workers.stop()


@pytest.mark.asyncio
async def test_stop_cancels_the_running_tasks():
    workers = KeyedWorkers(_recorder([]), sleep=_noop_sleep)
    workers.start()
    workers.submit("a")
    task = workers._tasks["a"]

    await workers.stop()

    assert task.cancelled() or task.done()
    assert workers._tasks == {}


@pytest.mark.asyncio
async def test_after_stop_a_submit_starts_nothing():
    workers = KeyedWorkers(_recorder([]), sleep=_noop_sleep)
    workers.start()
    await workers.stop()

    workers.submit("a")

    assert workers._tasks == {}


@pytest.mark.asyncio
async def test_a_retired_worker_releases_its_queue():
    workers = KeyedWorkers(_recorder([]), idle_limit=2, sleep=_noop_sleep)
    workers.start()

    workers.submit("a")
    await _settle()

    assert workers._queues == {}


@pytest.mark.asyncio
async def test_a_queue_that_still_holds_work_survives_the_retirement():
    async def step(key, queue):
        return None

    workers = KeyedWorkers(step, idle_limit=2, sleep=_noop_sleep)
    workers.start()

    workers.submit("a", "unbearbeitet")
    await _settle()

    assert workers._queues["a"].get_nowait() == "unbearbeitet"


@pytest.mark.asyncio
async def test_a_submit_after_the_release_gets_a_working_queue_again():
    received = []

    async def step(key, queue):
        while not queue.empty():
            received.append(queue.get_nowait())
        return None

    workers = KeyedWorkers(step, idle_limit=2, sleep=_noop_sleep)
    workers.start()

    workers.submit("a", "erst")
    await _settle()
    workers.submit("a", "dann")
    await _settle()
    await workers.stop()

    assert received == ["erst", "dann"]


@pytest.mark.asyncio
async def test_stop_releases_the_empty_queues():
    workers = KeyedWorkers(_recorder([]), sleep=_noop_sleep)
    workers.start()
    workers.submit("a")
    await _settle(2)
    assert "a" in workers._queues

    await workers.stop()
    await _settle()

    assert workers._queues == {}


@pytest.mark.asyncio
async def test_a_failing_step_backs_off_instead_of_spinning():
    slept = []

    async def failing(key, queue):
        raise ConnectionError("remote server unreachable")

    async def sleep(seconds=None):
        slept.append(seconds)
        await asyncio.sleep(0)

    workers = KeyedWorkers(failing, failure_limit=4, sleep=sleep)
    workers.start()

    workers.submit("a")
    await _settle()
    await workers.stop()

    assert slept[:4] == [1.0, 2.0, 4.0, 8.0]


@pytest.mark.asyncio
async def test_the_backoff_is_capped():
    slept = []

    async def failing(key, queue):
        raise ConnectionError("remote server unreachable")

    async def sleep(seconds=None):
        slept.append(seconds)
        await asyncio.sleep(0)

    workers = KeyedWorkers(failing, failure_limit=20, sleep=sleep)
    workers.start()

    workers.submit("a")
    await _settle(200)
    await workers.stop()

    assert max(slept) == workers_module.BACKOFF_MAX


@pytest.mark.asyncio
async def test_a_worker_abandons_a_key_that_keeps_failing():
    calls = []

    async def failing(key, queue):
        calls.append(key)
        raise ConnectionError("remote server unreachable")

    workers = KeyedWorkers(failing, failure_limit=3, sleep=_noop_sleep)
    workers.start()

    workers.submit("a", "item")
    await _settle()

    assert len(calls) == 4
    assert workers._tasks == {}
    assert workers._queues == {}


@pytest.mark.asyncio
async def test_a_step_that_recovers_forgets_the_backoff():
    slept = []
    calls = []

    async def flaky(key, queue):
        calls.append(key)
        if len(calls) in (1, 2, 4):
            raise ConnectionError("remote server unreachable")
        return None

    async def sleep(seconds=None):
        slept.append(seconds)
        await asyncio.sleep(0)

    workers = KeyedWorkers(flaky, idle_limit=5, failure_limit=4, sleep=sleep)
    workers.start()

    workers.submit("a")
    await _settle()
    await workers.stop()

    assert slept[:4] == [1.0, 2.0, None, 1.0]


@pytest.mark.asyncio
async def test_a_worker_without_an_idle_budget_retires_at_once():
    slept = []

    async def idle(key, queue):
        return None

    async def sleep(seconds=None):
        slept.append(seconds)
        await asyncio.sleep(0)

    workers = KeyedWorkers(idle, idle_limit=0, sleep=sleep)
    workers.start()

    workers.submit("a")
    await _settle()

    assert workers._tasks == {}
    assert workers._queues == {}
    assert slept == []


@pytest.mark.asyncio
async def test_a_retiring_worker_hands_waiting_work_to_a_new_one():
    seen = []

    async def step(key, queue):
        seen.append(list(queue._queue))
        return None

    workers = KeyedWorkers(step, idle_limit=0, sleep=_noop_sleep)
    workers.start()
    workers.submit("a")
    task = workers._tasks["a"]
    await _settle(2)
    workers.queue("a").put_nowait("spaet")
    workers._retire("a", task)
    await _settle()
    await workers.stop()

    assert ["spaet"] in seen


@pytest.mark.asyncio
async def test_a_step_that_asks_for_a_delay_is_not_called_again_immediately():
    calls = []
    slept = []

    async def step(key, queue):
        calls.append(key)
        await asyncio.sleep(0)
        return 60.0

    async def sleep(seconds=None):
        slept.append(seconds)
        await asyncio.sleep(0)

    workers = KeyedWorkers(step, sleep=sleep)
    workers.start()

    workers.submit("a")
    await _settle(10)
    await workers.stop()

    assert slept and all(seconds == 60.0 for seconds in slept)


@pytest.mark.asyncio
async def test_a_step_that_asks_to_continue_sleeps_the_default_window():
    slept = []

    async def step(key, queue):
        await asyncio.sleep(0)
        return 0.0

    async def sleep(seconds=None):
        slept.append(seconds)
        await asyncio.sleep(0)

    workers = KeyedWorkers(step, sleep=sleep)
    workers.start()

    workers.submit("a")
    await _settle(10)
    await workers.stop()

    assert slept and all(seconds == 0.0 for seconds in slept)


@pytest.mark.asyncio
async def test_the_jittered_sleep_waits_at_least_the_asked_time():
    waited = []

    async def _record(seconds):
        waited.append(seconds)

    with patch.object(workers_module.asyncio, "sleep", _record):
        await workers_module.jittered_sleep(100.0)

    assert 100.0 <= waited[0] <= 100.0 + workers_module.spread(100.0)


@pytest.mark.asyncio
async def test_the_jittered_sleep_without_a_time_uses_the_default_window():
    waited = []

    async def _record(seconds):
        waited.append(seconds)

    with patch.object(workers_module.asyncio, "sleep", _record):
        await workers_module.jittered_sleep()

    assert workers_module.SLEEP_MIN <= waited[0] <= workers_module.SLEEP_MAX


def test_the_spread_grows_with_the_time_it_spreads():
    assert workers_module.spread(100.0) < workers_module.spread(1000.0)


def test_a_short_wait_is_still_spread():
    assert workers_module.spread(0.0) == workers_module.SPREAD_MIN
    assert workers_module.spread(-5.0) == workers_module.SPREAD_MIN


def test_the_spread_has_an_upper_bound():
    assert workers_module.spread(10_000_000.0) == workers_module.SPREAD_MAX


def test_a_long_wait_is_spread_wide_enough_to_separate_two_instances():
    assert workers_module.spread(3600.0) >= 60.0


@pytest.mark.asyncio
async def test_the_claim_spread_waits_a_moment_before_the_claim():
    waited = []

    async def _record(seconds):
        waited.append(seconds)

    with patch.object(workers_module.asyncio, "sleep", _record):
        await workers_module.claim_spread()

    assert 0.0 <= waited[0] <= workers_module.CLAIM_SPREAD


@pytest.mark.asyncio
async def test_two_instances_draw_their_own_claim_spread():
    waited = []

    async def _record(seconds):
        waited.append(seconds)

    with patch.object(workers_module, "CLAIM_SPREAD", 1.0), \
         patch.object(workers_module.asyncio, "sleep", _record):
        for _ in range(50):
            await workers_module.claim_spread()

    assert len(set(waited)) > 1


@pytest.mark.asyncio
async def test_the_jittered_sleep_spreads_what_it_waits():
    waited = []

    async def _record(seconds):
        waited.append(seconds)

    with patch.object(workers_module.asyncio, "sleep", _record):
        for _ in range(50):
            await workers_module.jittered_sleep(100.0)

    assert len(set(waited)) > 1
    assert max(waited) > 100.0

