# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime, timezone
from unittest.mock import AsyncMock, Mock

import pytest

import profed.components.api.c2s.shared.known_accounts.storage as module
from profed.identity import account_id

NOW = datetime(2026, 4, 1, 12, 0, 0, tzinfo=timezone.utc)
ACCOUNT = {"id": "1234", "acct": "alice@example.com", "username": "alice", "created_at": "2026-01-01T00:00:00+00:00"}


@pytest.fixture
def fake_pool():
    conn = Mock()
    conn.execute = AsyncMock()
    conn.fetchrow = AsyncMock()

    class _Ctx:
        async def __aenter__(self): return conn
        async def __aexit__(self, *_): pass

    pool = Mock()
    pool.acquire = Mock(return_value=_Ctx())

    backup = module._instance
    module._instance = module._Storage(pool)
    yield pool
    module._instance = backup


def flat(sql):
    return " ".join(sql.split())


async def executed(fake_pool):
    async with fake_pool.acquire() as conn:
        return [(flat(call.args[0]), call.args[1:]) for call in conn.execute.await_args_list]


async def test_an_account_hangs_on_its_address_and_not_on_its_handle(fake_pool):
    await (await module.storage()).ensure_schema()

    table = (await executed(fake_pool))[0][0]
    assert "actor_url TEXT PRIMARY KEY" in table
    assert "account_id BIGINT UNIQUE NOT NULL" in table
    assert "acct TEXT NOT NULL" in table


async def test_a_known_account_takes_over_everything_but_its_id(fake_pool):
    await (await module.storage()).upsert(1234, "alice@example.com", "https://example.com/actors/alice", ACCOUNT, NOW)

    [(sql, values)] = await executed(fake_pool)
    changes = sql.split("ON CONFLICT (actor_url) DO UPDATE SET ")[1]
    assert "acct = EXCLUDED.acct, acct_local = EXCLUDED.acct_local, " in changes
    assert "'id', known_accounts.account_id::text" in changes
    assert "account_id = " not in changes
    assert values == (1234,
                      int(account_id("https://example.com/actors/alice")),
                      "alice@example.com",
                      "https://example.com/actors/alice",
                      ACCOUNT,
                      NOW)


async def test_the_latest_account_with_a_handle_is_meant_by_it(fake_pool):
    async with fake_pool.acquire() as conn:
        conn.fetchrow.return_value = None
        await (await module.storage()).get_by_acct("alice@example.com")

        assert flat(conn.fetchrow.await_args.args[0]).endswith(
            "WHERE acct = $1 OR acct_local = $1 ORDER BY last_webfinger_at DESC LIMIT 1")


@pytest.mark.asyncio
async def test_get_by_id_returns_row(fake_pool):
    store = await module.storage()
    async with fake_pool.acquire() as conn:
        conn.fetchrow.return_value = {"account_id": 1234,
                                      "acct": "alice@example.com",
                                      "actor_url": "https://example.com/actors/alice",
                                      "actor_data": ACCOUNT,
                                      "last_webfinger_at": NOW}
        result = await store.get_by_id(1234)

    assert result is not None
    assert result["acct"] == "alice@example.com"


@pytest.mark.asyncio
async def test_get_by_actor_url_returns_row(fake_pool):
    store = await module.storage()
    async with fake_pool.acquire() as conn:
        conn.fetchrow.return_value = {"account_id": 1234,
                                      "acct": "bob@remote.example",
                                      "actor_url": "https://remote.example/actors/bob",
                                      "account": ACCOUNT,
                                      "last_webfinger_at": NOW}
        result = await store.get_by_actor_url("https://remote.example/actors/bob")

        sql = conn.fetchrow.await_args.args[0]
    assert flat(sql).endswith("WHERE actor_url = $1")
    assert result["actor_url"] == "https://remote.example/actors/bob"


@pytest.mark.asyncio
async def test_get_by_id_returns_none_when_missing(fake_pool):
    store = await module.storage()
    async with fake_pool.acquire() as conn:
        conn.fetchrow.return_value = None
        result = await store.get_by_id(9999)

    assert result is None


@pytest.mark.asyncio
async def test_get_by_acct_returns_row(fake_pool):
    store = await module.storage()
    async with fake_pool.acquire() as conn:
        conn.fetchrow.return_value = {"account_id": 1234,
                                      "acct": "alice@example.com",
                                      "actor_url": "https://example.com/actors/alice",
                                      "actor_data": ACCOUNT,
                                      "last_webfinger_at": NOW}
        result = await store.get_by_acct("alice@example.com")

    assert result is not None
    assert result["account_id"] == 1234


@pytest.mark.asyncio
async def test_update_merges_account(fake_pool):
    store = await module.storage()
    await store.update(1234, {"followers_count": 5})

    async with fake_pool.acquire() as conn:
        conn.execute.assert_called_once()
        sql = conn.execute.call_args[0][0]
        assert "UPDATE" in sql
        assert "||" in sql


@pytest.mark.asyncio
async def test_delete_removes_row(fake_pool):
    store = await module.storage()
    await store.delete(1234)

    async with fake_pool.acquire() as conn:
        sql = conn.execute.call_args[0][0]
        assert "DELETE" in sql


@pytest.mark.asyncio
async def test_storage_raises_when_not_initialized():
    backup = module._instance
    module._instance = None
    with pytest.raises(RuntimeError):
        await module.storage()
    module._instance = backup

