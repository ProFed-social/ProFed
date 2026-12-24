# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio
import pathlib
import re
import pytest
from unittest.mock import AsyncMock, MagicMock
from profed.core.persistence.base_storage import BATCH, BaseStorage, batching, runs


INSERT = "INSERT INTO t (k) VALUES ($1)"

DELETE = "DELETE FROM t WHERE k = $1"


class FakePool:
    def __init__(self):
        self.handed_out = []
        self.calls = []

    def acquire(self):
        conn = MagicMock()
        conn.execute = AsyncMock(side_effect=lambda sql, *args: self.calls.append(("execute", sql, args)))
        conn.executemany = AsyncMock(side_effect=lambda sql, rows: self.calls.append(("executemany", sql, list(rows))))
        conn.fetchrow = AsyncMock(side_effect=lambda sql, *args: self.calls.append(("fetchrow", sql, args)))
        conn.fetch = AsyncMock(side_effect=lambda sql, *args: self.calls.append(("fetch", sql, args)) or [])
        self.handed_out.append(conn)

        return MagicMock(__aenter__=AsyncMock(return_value=conn), __aexit__=AsyncMock(return_value=False))


@pytest.fixture
def pool():
    return FakePool()


@pytest.fixture
def store(pool):
    return BaseStorage(pool)


def test_the_same_statement_in_a_row_becomes_one_group():
    assert runs([(INSERT, (1,)), (INSERT, (2,)), (INSERT, (3,))]) == [(INSERT, [(1,), (2,), (3,)])]


def test_a_different_statement_starts_a_new_group():
    assert runs([(INSERT, (1,)), (DELETE, (1,)), (INSERT, (2,))]) == [(INSERT, [(1,)]),
                                                                      (DELETE, [(1,)]),
                                                                      (INSERT, [(2,)])]


def test_the_groups_keep_the_order_they_were_written_in():
    assert [sql for sql, _ in runs([(DELETE, (1,)), (INSERT, (1,)), (INSERT, (2,)), (DELETE, (2,))])] == [DELETE,
                                                                                                          INSERT,
                                                                                                          DELETE]


def test_nothing_buffered_is_no_group():
    assert runs([]) == []


@pytest.mark.asyncio
async def test_a_statement_outside_a_batch_goes_to_the_database_at_once(store, pool):
    await store.execute(INSERT, 1)

    assert pool.calls == [("execute", INSERT, (1,))]


@pytest.mark.asyncio
async def test_a_statement_inside_a_batch_waits(store, pool):
    async with store.batched():
        await store.execute(INSERT, 1)

        assert pool.calls == []


@pytest.mark.asyncio
async def test_what_was_collected_is_written_when_the_batch_ends(store, pool):
    async with store.batched():
        await store.execute(INSERT, 1)
        await store.execute(INSERT, 2)

    assert pool.calls == [("executemany", INSERT, [(1,), (2,)])]
    assert len(pool.handed_out) == 1


@pytest.mark.asyncio
async def test_a_single_statement_is_not_sent_as_a_batch(store, pool):
    async with store.batched():
        await store.execute(INSERT, 1)

    assert pool.calls == [("execute", INSERT, (1,))]


@pytest.mark.asyncio
async def test_statements_of_different_shape_keep_their_order(store, pool):
    async with store.batched():
        await store.execute(INSERT, 1)
        await store.execute(INSERT, 2)
        await store.execute(DELETE, 1)
        await store.execute(INSERT, 3)

    assert pool.calls == [("executemany", INSERT, [(1,), (2,)]), ("execute", DELETE, (1,)), ("execute", INSERT, (3,))]


@pytest.mark.asyncio
async def test_a_full_buffer_is_written_without_waiting_for_the_end(store, pool):
    async with store.batched():
        for number in range(BATCH):
            await store.execute(INSERT, number)

        assert pool.calls == [("executemany", INSERT, [(number,) for number in range(BATCH)])]


class SlowPool(FakePool):
    def __init__(self):
        super().__init__()
        self.gate = asyncio.Event()

    def acquire(self):
        handed = super().acquire()
        conn = self.handed_out[-1]
        record = conn.executemany.side_effect

        async def slow(sql, rows):
            self.calls.append(("begin", sql))
            if len(self.handed_out) == 1:
                await self.gate.wait()
            record(sql, rows)

        conn.executemany = AsyncMock(side_effect=slow)
        return handed


@pytest.fixture
def slow_pool():
    return SlowPool()


@pytest.fixture
def slow_store(slow_pool):
    return BaseStorage(slow_pool)


async def released(pool):
    await asyncio.sleep(.01)
    pool.gate.set()


async def two_full_buffers(store, pool):
    async def first():
        for number in range(BATCH):
            await store.execute(INSERT, number)

    async def second():
        await asyncio.sleep(0)
        for number in range(BATCH):
            await store.execute(DELETE, number)

    async with store.batched():
        await asyncio.gather(first(), second(), released(pool))


@pytest.mark.asyncio
async def test_a_second_flush_waits_until_the_first_is_written(slow_store, slow_pool):
    await two_full_buffers(slow_store, slow_pool)

    assert [call[0] for call in slow_pool.calls] == ["begin", "executemany", "begin", "executemany"]


@pytest.mark.asyncio
async def test_flushes_write_in_the_order_the_statements_came(slow_store, slow_pool):
    await two_full_buffers(slow_store, slow_pool)

    assert [call[1] for call in slow_pool.calls if call[0] == "executemany"] == [INSERT, DELETE]


@pytest.mark.asyncio
async def test_a_flush_cancelled_while_it_waits_leaves_its_statements_to_the_next(slow_store, slow_pool):
    async def first():
        for number in range(BATCH):
            await slow_store.execute(INSERT, number)

    async def second():
        for number in range(BATCH):
            await slow_store.execute(DELETE, number)

    async with slow_store.batched():
        writing = asyncio.create_task(first())
        await asyncio.sleep(0)
        waiting = asyncio.create_task(second())
        await asyncio.sleep(0)
        waiting.cancel()
        slow_pool.gate.set()
        await asyncio.gather(writing, waiting, return_exceptions=True)

    assert [call[1] for call in slow_pool.calls if call[0] == "executemany"] == [INSERT, DELETE]


@pytest.mark.asyncio
async def test_a_write_outside_a_batch_waits_for_the_batch_still_being_written(slow_store, slow_pool):
    async def batch():
        async with slow_store.batched():
            await slow_store.execute(INSERT, 1)
            await slow_store.execute(INSERT, 2)

    async def live():
        await asyncio.sleep(0)
        await slow_store.execute(DELETE, 1)

    await asyncio.gather(batch(), live(), released(slow_pool))

    assert [call[:2] for call in slow_pool.calls] == [("begin", INSERT), ("executemany", INSERT), ("execute", DELETE)]


@pytest.mark.asyncio
async def test_nothing_is_read_out_of_a_buffer(store, pool):
    async with store.batched():
        await store.execute(INSERT, 1)
        await store.fetch_one("SELECT 1")

    assert pool.calls == [("execute", INSERT, (1,)), ("fetchrow", "SELECT 1", ())]


@pytest.mark.asyncio
async def test_a_list_is_read_with_the_buffer_written_first(store, pool):
    async with store.batched():
        await store.execute(INSERT, 1)
        await store.fetch_all("SELECT 2")

    assert [call[0] for call in pool.calls] == ["execute", "fetch"]


@pytest.mark.asyncio
async def test_a_batch_inside_a_batch_writes_once_at_the_outer_end(store, pool):
    async with store.batched():
        async with store.batched():
            await store.execute(INSERT, 1)

        assert pool.calls == []

    assert pool.calls == [("execute", INSERT, (1,))]


@pytest.mark.asyncio
async def test_a_batch_that_fails_still_writes_what_it_collected(store, pool):
    with pytest.raises(RuntimeError):
        async with store.batched():
            await store.execute(INSERT, 1)
            raise RuntimeError("boom")

    assert pool.calls == [("execute", INSERT, (1,))]


@pytest.mark.asyncio
async def test_two_projections_rebuilding_together_share_the_buffer_in_order(store, pool):
    async def one():
        for number in (1, 3, 5):
            await store.execute(INSERT, number)
            await asyncio.sleep(0)

    async def other():
        for number in (2, 4, 6):
            await store.execute(DELETE, number)
            await asyncio.sleep(0)

    async with store.batched():
        await asyncio.gather(one(), other())

    assert [(call[0], call[2]) for call in pool.calls] == [("execute", (1,)),
                                                           ("execute", (2,)),
                                                           ("execute", (3,)),
                                                           ("execute", (4,)),
                                                           ("execute", (5,)),
                                                           ("execute", (6,))]


@pytest.mark.asyncio
async def test_a_rebuild_that_is_cancelled_in_the_middle_says_nothing_about_it(store, pool):
    started = asyncio.Event()

    async def rebuilding():
        async with store.batched():
            await store.execute(INSERT, 1)
            started.set()
            await asyncio.sleep(3600)

    task = asyncio.create_task(rebuilding())
    await started.wait()
    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task

    assert task.cancelled()


@pytest.mark.asyncio
async def test_several_storages_are_batched_together(pool):
    first, second = BaseStorage(pool), BaseStorage(pool)

    async with batching(first, second):
        await first.execute(INSERT, 1)
        await second.execute(DELETE, 2)

        assert pool.calls == []

    assert {call[1] for call in pool.calls} == {INSERT, DELETE}


@pytest.mark.asyncio
async def test_batching_nothing_is_allowed(pool):
    async with batching():
        pass

    assert pool.calls == []


COMPONENTS = pathlib.Path(__file__).resolve().parents[2] / "src" / "profed" / "components"

UNBATCHED = {"api"}


def _rebuilding():
    return sorted(path.parent.name
                  for path in COMPONENTS.glob("*/__init__.py")
                  if re.search(r"rebuild\w*\(", path.read_text()) and path.parent.name not in UNBATCHED)


@pytest.mark.parametrize("component", _rebuilding())
def test_a_component_batches_the_writes_of_its_rebuild(component):
    assert ".batched()" in (COMPONENTS / component / "__init__.py").read_text(), \
        f"{component} replays its topics without batching its writes, which costs a round trip per event"


def test_the_components_that_rebuild_are_known():
    assert len(_rebuilding()) == 15


def picky() -> tuple:
    calls = []

    def accepted(arguments):
        if "bad" in arguments:
            raise ValueError("bad")

    async def execute(sql, *arguments):
        await asyncio.sleep(0)
        accepted(arguments)
        calls.append(arguments)

    async def executemany(sql, rows):
        for arguments in rows:
            accepted(arguments)
        calls.extend(rows)

    conn = MagicMock(execute=execute, executemany=executemany, fetch=AsyncMock(return_value=[]))
    connected = MagicMock(__aenter__=AsyncMock(return_value=conn), __aexit__=AsyncMock(return_value=False))
    return BaseStorage(MagicMock(acquire=MagicMock(return_value=connected))), calls


@pytest.mark.parametrize("bad", [(1,), (2,), (3,), (1, 3), (1, 2, 3)])
async def test_a_batch_leaves_out_only_the_rows_that_cannot_be_stored(caplog, bad):
    store, calls = picky()

    async with store.batched():
        for number in (1, 2, 3):
            await store.execute(INSERT, number, "bad" if number in bad else "good")

    assert calls == [(number, "good") for number in (1, 2, 3) if number not in bad]
    assert len([record for record in caplog.records if "cannot be stored" in record.getMessage()]) == len(bad)


async def test_a_read_within_a_batch_does_not_stumble_over_an_earlier_row(caplog):
    store, _ = picky()

    async with store.batched():
        await store.execute(INSERT, "bad")
        assert await store.fetch_all("SELECT 1") == []

    assert "cannot be stored" in caplog.text


async def test_outside_a_batch_the_writer_is_told():
    store, calls = picky()

    with pytest.raises(ValueError):
        await store.execute(INSERT, "bad")
    await store.execute(INSERT, "good")

    assert calls == [("good",)]


async def test_only_the_writers_of_the_bad_rows_are_told():
    store, calls = picky()

    results = await asyncio.gather(*(store.execute(INSERT, *row) for row in (("a",), ("bad", 1), ("b",), ("bad", 2))),
                                   return_exceptions=True)

    assert [type(result).__name__ for result in results] == ["NoneType", "ValueError", "NoneType", "ValueError"]
    assert sorted(calls) == [("a",), ("b",)]


async def test_a_lost_connection_is_not_taken_for_a_bad_row():
    store = BaseStorage(MagicMock(acquire=MagicMock(side_effect=OSError())))

    with pytest.raises(OSError):
        async with store.batched():
            await store.execute(INSERT, 1)

