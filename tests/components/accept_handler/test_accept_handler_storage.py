# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import re
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock

import pytest

from profed.components.accept_handler import storage as storage_module


@pytest.fixture
def conn():
    return MagicMock(execute=AsyncMock(), fetchrow=AsyncMock(return_value=None), fetch=AsyncMock(return_value=[]))


@pytest.fixture
def pool(conn, monkeypatch):
    connected = MagicMock(__aenter__=AsyncMock(return_value=conn), __aexit__=AsyncMock(return_value=False))
    opened = AsyncMock(return_value=MagicMock(acquire=MagicMock(return_value=connected)))
    monkeypatch.setattr(storage_module, "init_pool", opened)
    return opened


@pytest.fixture
async def store(pool):
    init, storage = storage_module.held()
    await init({"database": "components"})
    return await storage()


def said(call):
    return re.sub(r"\s+", " ", call.args[0]).strip(), list(call.args[1:])


def at():
    return datetime(2026, 12, 24, tzinfo=timezone.utc)


async def test_the_database_is_the_configured_one(store, pool):
    pool.assert_awaited_once_with({"database": "components"})


async def test_there_is_one_request_and_one_answer_for_each_pair(store, conn):
    await store.ensure_schema()

    statements = [said(call)[0] for call in conn.execute.await_args_list]
    assert [sql.split(" (")[0] for sql in statements] == [
        f"CREATE UNLOGGED TABLE IF NOT EXISTS accept_handler.{name}" for name in ("requests", "accepts")]
    assert all("PRIMARY KEY (follower, following)" in sql for sql in statements)


async def test_the_latest_request_counts(store, conn):
    await store.requested("f", "o", at())

    sql, arguments = said(conn.execute.await_args)
    assert "INSERT INTO accept_handler.requests" in sql
    assert sql.endswith("SET requested_at = EXCLUDED.requested_at")
    assert arguments == ["f", "o", at()]


async def test_a_request_is_closed(store, conn):
    await store.closed("f", "o")

    sql, arguments = said(conn.execute.await_args)
    assert sql == "DELETE FROM accept_handler.requests WHERE follower = $1 AND following = $2"
    assert arguments == ["f", "o"]


async def test_the_latest_accept_counts(store, conn):
    await store.accepted("f", "o", 7, at())

    sql, arguments = said(conn.execute.await_args)
    assert "INSERT INTO accept_handler.accepts" in sql
    assert sql.endswith("SET sequence_id = EXCLUDED.sequence_id, received_at = EXCLUDED.received_at")
    assert arguments == ["f", "o", 7, at()]


@pytest.mark.parametrize("row, sequence_id", [({"sequence_id": 7}, 7), (None, None)])
async def test_an_accept_answers_a_request_that_is_not_younger(store, conn, row, sequence_id):
    conn.fetchrow.return_value = row
    conn.fetch.return_value = [row] if row else []

    assert await store.answer("f", "o") == sequence_id

    sql, arguments = said((conn.fetchrow.await_args_list + conn.fetch.await_args_list)[0])
    assert ("JOIN accept_handler.accepts AS accept ON accept.follower = request.follower AND "
            "accept.following = request.following AND accept.received_at >= request.requested_at") in sql
    assert sql.endswith("WHERE request.follower = $1 AND request.following = $2")
    assert arguments == ["f", "o"]


async def test_an_uninitialised_storage_says_so():
    init, storage = storage_module.held()

    with pytest.raises(RuntimeError, match="accept_handler"):
        await storage()

