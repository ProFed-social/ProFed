# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock
from profed.components.known_servers import storage as module


HOST = "pleroma.test"

NOW = datetime(2026, 9, 13, 12, 0, tzinfo=timezone.utc)


@pytest.fixture
def fake_conn():
    conn = MagicMock()
    conn.execute = AsyncMock()
    conn.fetch = AsyncMock(return_value=[{"host": HOST}])
    return conn


@pytest.fixture
def fake_pool(fake_conn, monkeypatch):
    pool = MagicMock()
    pool.acquire = MagicMock(return_value=MagicMock(__aenter__=AsyncMock(return_value=fake_conn),
                                                    __aexit__=AsyncMock(return_value=False)))
    monkeypatch.setattr(module, "init_pool", AsyncMock(return_value=pool))
    module._instance = None

    yield pool

    module._instance = None


async def a_storage(fake_pool):
    await module.init({})
    return await module.storage()


@pytest.mark.asyncio
async def test_the_schema_holds_one_inspection_and_one_claim_per_host(fake_pool, fake_conn):
    await (await a_storage(fake_pool)).ensure_schema()

    statements = [call.args[0] for call in fake_conn.execute.await_args_list]
    assert any("known_servers.inspection" in s and "PRIMARY KEY (host)" in s for s in statements)
    assert any("known_servers.claim" in s and "PRIMARY KEY (object_id)" in s for s in statements)
    assert any("claim_due" in s and "next_due_at" in s for s in statements)


@pytest.mark.asyncio
async def test_the_inspection_table_knows_nothing_about_the_schedule(fake_pool, fake_conn):
    await (await a_storage(fake_pool)).ensure_schema()

    inspection = next(call.args[0]
                      for call in fake_conn.execute.await_args_list
                      if "known_servers.inspection" in call.args[0])
    assert "next_due_at" not in inspection
    assert "failures" not in inspection


@pytest.mark.asyncio
async def test_a_check_is_recorded_with_what_it_was_read_with(fake_pool, fake_conn):
    await (await a_storage(fake_pool)).record_check(HOST, NOW, NOW, "Mon, 01 Dec 2026", '"a"', "h")

    sql, *args = fake_conn.execute.await_args.args
    assert "ON CONFLICT (host) DO UPDATE" in sql
    assert args == [HOST, NOW, NOW, "Mon, 01 Dec 2026", '"a"', "h"]


@pytest.mark.asyncio
async def test_the_hosts_we_know_are_what_is_looked_at(fake_pool, fake_conn):
    fake_conn.fetch.return_value = [{"object_id": HOST}]

    assert await (await a_storage(fake_pool)).due(NOW, timedelta(minutes=5)) == [HOST]

    assert "known_servers.host AS s LEFT JOIN" in fake_conn.fetch.await_args.args[0]
    assert "c.object_id = s.host" in fake_conn.fetch.await_args.args[0]

