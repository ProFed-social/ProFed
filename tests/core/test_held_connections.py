# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio
import pathlib
import pytest
import re
from unittest.mock import AsyncMock, MagicMock
from profed.core.persistence.base_storage import BaseStorage
from profed.core.persistence.db_connections import held, held_connection


SOURCE = pathlib.Path(__file__).resolve().parents[2] / "src" / "profed"

ACQUIRE = re.compile(r"[\w.]*pool\.acquire\(\)")

ALLOWED = {"core/persistence/db_connections.py", "core/message_bus/postgresql/notifications.py"}


class FakePool:
    def __init__(self):
        self.handed_out = []
        self.returned = []

    def acquire(self):
        conn = MagicMock(name=f"conn{len(self.handed_out)}")
        conn.execute = AsyncMock()
        self.handed_out.append(conn)

        return MagicMock(__aenter__=AsyncMock(return_value=conn),
                         __aexit__=AsyncMock(side_effect=lambda *a: self.returned.append(conn) and None))


@pytest.fixture
def pool():
    return FakePool()


@pytest.mark.asyncio
async def test_a_connection_is_taken_for_the_block(pool):
    async with held(pool) as conn:
        assert conn is pool.handed_out[0]

    assert len(pool.handed_out) == 1
    assert pool.returned == [conn]


@pytest.mark.asyncio
async def test_the_same_task_asking_again_gets_the_connection_it_already_holds(pool):
    async with held(pool) as outer:
        async with held(pool) as inner:
            assert inner is outer

    assert len(pool.handed_out) == 1


@pytest.mark.asyncio
async def test_nothing_in_a_held_block_can_need_a_second_connection(pool):
    async with held(pool):
        for _ in range(5):
            async with held(pool):
                pass

    assert len(pool.handed_out) == 1


@pytest.mark.asyncio
async def test_the_connection_is_let_go_after_the_block(pool):
    async with held(pool):
        assert held_connection(pool) is not None

    assert held_connection(pool) is None


@pytest.mark.asyncio
async def test_a_failing_block_lets_its_connection_go(pool):
    with pytest.raises(RuntimeError):
        async with held(pool):
            raise RuntimeError("boom")

    assert held_connection(pool) is None
    assert len(pool.returned) == 1


@pytest.mark.asyncio
async def test_two_tasks_hold_their_own_connection(pool):
    started = asyncio.Event()

    async def first():
        async with held(pool) as conn:
            started.set()
            await asyncio.sleep(0)
            return conn

    async def second():
        await started.wait()
        async with held(pool) as conn:
            return conn

    one, other = await asyncio.gather(first(), second())

    assert one is not other
    assert len(pool.handed_out) == 2


@pytest.mark.asyncio
async def test_another_pool_is_not_the_one_being_held(pool):
    elsewhere = FakePool()

    async with held(pool):
        async with held(elsewhere) as other:
            assert other is elsewhere.handed_out[0]

    assert len(pool.handed_out) == 1
    assert len(elsewhere.handed_out) == 1


@pytest.mark.asyncio
async def test_a_storage_sends_a_whole_page_of_statements_on_one_connection(pool):
    store = BaseStorage(pool)

    async with held(pool):
        for i in range(200):
            await store.execute("INSERT INTO t (k) VALUES ($1)", i)

    assert len(pool.handed_out) == 1
    assert pool.handed_out[0].execute.await_count == 200


@pytest.mark.asyncio
async def test_a_storage_on_its_own_takes_a_connection_per_statement(pool):
    store = BaseStorage(pool)

    for i in range(3):
        await store.execute("INSERT INTO t (k) VALUES ($1)", i)

    assert len(pool.handed_out) == 3


def _sites():
    return [(str(path.relative_to(SOURCE)), line + 1)
            for path in sorted(SOURCE.rglob("*.py"))
            for line, text in enumerate(path.read_text().split("\n"))
            if ACQUIRE.search(text)]


def test_every_connection_is_taken_through_the_binding():
    assert [site for site in _sites() if site[0] not in ALLOWED] == [], \
        "pool.acquire() outside held() can make one task need two connections, which can exhaust the pool"


def test_the_binding_and_the_listener_are_the_only_places_that_take_a_connection_directly():
    assert {path for path, _ in _sites()} == ALLOWED

