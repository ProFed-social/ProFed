# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import re
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock

import pytest

from profed.components.move_handler import storage as storage_module


@pytest.fixture
def conn():
    return MagicMock(execute=AsyncMock(), fetch=AsyncMock(return_value=[]))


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


async def test_the_tables_are_projections_with_their_keys(store, conn):
    await store.ensure_schema()

    statements = [said(call)[0] for call in conn.execute.await_args_list]
    assert [sql.split(" (")[0] for sql in statements[:3]] == [
        f"CREATE UNLOGGED TABLE IF NOT EXISTS move_handler.{name}" for name in ("follows", "actors", "moves")]
    assert "PRIMARY KEY (follower, following)" in statements[0]
    assert "actor_url TEXT PRIMARY KEY" in statements[1]
    assert "PRIMARY KEY (activity_id, follower)" in statements[2]
    assert [sql.split(" ON ")[1] for sql in statements[3:]] == ["move_handler.moves (source)",
                                                                "move_handler.moves (target)"]


async def test_a_relation_keeps_when_it_began(store, conn):
    await store.followed("f", "o", at(), "f#1")

    sql, arguments = said(conn.execute.await_args)
    assert "ON CONFLICT (follower, following) DO UPDATE" in sql
    assert "SET accepted_at = COALESCE(follows.accepted_at, EXCLUDED.accepted_at)" in sql
    assert "follow_activity_id = COALESCE(EXCLUDED.follow_activity_id, follows.follow_activity_id)" in sql
    assert arguments == ["f", "o", at(), "f#1"]


async def test_a_relation_ends(store, conn):
    await store.unfollowed("f", "o")

    assert said(conn.execute.await_args) == ("DELETE FROM move_handler.follows WHERE follower = $1 AND following = $2",
                                             ["f", "o"])


async def test_the_latest_description_of_an_actor_counts(store, conn):
    await store.described("o", "n", ["x"])

    sql, arguments = said(conn.execute.await_args)
    assert "SET moved_to = EXCLUDED.moved_to, also_known_as = EXCLUDED.also_known_as" in sql
    assert arguments == ["o", "n", ["x"]]


async def test_a_move_is_announced_once_to_each_follower(store, conn):
    await store.announced("m", "f", "o", "n", at())

    sql, arguments = said(conn.execute.await_args)
    assert "ON CONFLICT (activity_id, follower) DO NOTHING" in sql
    assert arguments == ["m", "f", "o", "n", at()]


async def test_a_move_counts_when_the_new_account_agrees_and_the_follower_was_there_before(store, conn):
    conn.fetch.return_value = [{"activity_id": "m"}]

    assert await store.confirmed("o") == [{"activity_id": "m"}]

    sql, arguments = said(conn.fetch.await_args)
    assert "new.actor_url = move.target AND move.source = ANY(new.also_known_as)" in sql
    assert ("former.follower = move.follower AND former.following = move.source AND "
            "former.accepted_at <= move.received_at") in sql
    assert "present.follower = move.follower AND present.following = move.target) AS follows_target" in sql
    assert "WHERE $1 IN (move.source, move.target)" in sql
    assert arguments == ["o"]


async def test_the_old_account_can_only_object(store, conn):
    await store.confirmed("o")

    sql, _ = said(conn.fetch.await_args)
    assert "LEFT JOIN move_handler.actors AS old ON old.actor_url = move.source WHERE" in sql
    assert "COALESCE(old.moved_to, move.target) = move.target" in sql


async def test_an_uninitialised_storage_says_so():
    init, storage = storage_module.held()

    with pytest.raises(RuntimeError, match="move_handler"):
        await storage()

