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
    store = await module.storage()
    store.rebuild_finished()
    return store


@pytest.mark.asyncio
async def test_the_schema_holds_one_inspection_and_one_claim_per_host(fake_pool, fake_conn):
    await (await a_storage(fake_pool)).ensure_schema()

    statements = [call.args[0] for call in fake_conn.execute.await_args_list]
    assert any("known_servers.inspection" in s and "PRIMARY KEY (host)" in s for s in statements)
    assert any("known_servers.claim" in s and "PRIMARY KEY (host)" in s for s in statements)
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
async def test_a_claim_replaces_the_one_before_it(fake_pool, fake_conn):
    await (await a_storage(fake_pool)).record_resolution(HOST, 1, 2, "attempting", NOW, None)

    sql, *args = fake_conn.execute.await_args.args
    assert "ON CONFLICT (host) DO UPDATE" in sql
    assert args == [HOST, 1, 2, "attempting", NOW, None]


@pytest.mark.asyncio
async def test_the_times_of_a_claim_carry_their_type(fake_pool, fake_conn):
    await (await a_storage(fake_pool)).record_resolution(HOST, 1, 2, "failed", NOW, NOW)

    sql = fake_conn.execute.await_args.args[0]
    assert "CASE WHEN $4 = 'attempting' THEN $5::timestamptz END" in sql
    assert "CASE WHEN $4 <> 'attempting' THEN $5::timestamptz END" in sql
    assert "$6::timestamptz" in sql


@pytest.mark.asyncio
async def test_the_times_of_a_claim_belong_to_their_cycle(fake_pool, fake_conn):
    await (await a_storage(fake_pool)).record_resolution(HOST, 1, 2, "attempting", NOW, None)

    sql = " ".join(fake_conn.execute.await_args.args[0].split())
    assert "WHEN claim.cycle = EXCLUDED.cycle THEN COALESCE(claim.first_attempt_at," in sql
    assert "WHEN claim.cycle = EXCLUDED.cycle THEN COALESCE(EXCLUDED.attempted_at, claim.attempted_at)" in sql
    assert "WHEN claim.cycle = EXCLUDED.cycle THEN COALESCE(EXCLUDED.settled_at, claim.settled_at)" in sql
    assert "WHEN claim.cycle = EXCLUDED.cycle THEN COALESCE(EXCLUDED.next_due_at, claim.next_due_at)" in sql
    assert sql.count("ELSE EXCLUDED.") == 4


@pytest.mark.asyncio
async def test_the_claim_of_a_host_is_read_by_its_host(fake_pool, fake_conn):
    fake_conn.fetchrow = AsyncMock(return_value={"host": HOST, "cycle": 0})

    assert (await (await a_storage(fake_pool)).claim_of(HOST))["cycle"] == 0

    sql, *args = fake_conn.fetchrow.await_args.args
    assert "known_servers.claim" in sql and "next_due_at" in sql
    assert args == [HOST]


@pytest.mark.asyncio
async def test_due_hosts_come_from_the_claims_of_the_hosts_we_know(fake_pool, fake_conn):
    await (await a_storage(fake_pool)).due(NOW, timedelta(minutes=5))

    sql, *args = fake_conn.fetch.await_args.args
    assert "known_servers.host AS h LEFT JOIN" in sql and "known_servers.claim AS c" in sql
    assert "c.host IS NULL" in sql
    assert args == [NOW, timedelta(minutes=5)]


@pytest.mark.asyncio
async def test_a_host_somebody_is_checking_is_due_again_only_after_the_lease(fake_pool, fake_conn):
    await (await a_storage(fake_pool)).due(NOW, timedelta(minutes=5))

    sql = " ".join(fake_conn.fetch.await_args.args[0].split())
    assert "c.state = 'attempting' AND c.attempted_at <= $1::timestamptz - $2::interval" in sql


@pytest.mark.asyncio
async def test_a_result_without_a_next_turn_is_due_at_once(fake_pool, fake_conn):
    await (await a_storage(fake_pool)).due(NOW, timedelta(minutes=5))

    sql = " ".join(fake_conn.fetch.await_args.args[0].split())
    assert "COALESCE(c.next_due_at, $1::timestamptz) <= $1::timestamptz" in sql

