# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import re
from unittest.mock import AsyncMock, MagicMock

import pytest

from profed.federation import actor_accounts


@pytest.fixture
def conn():
    connection = MagicMock()
    connection.execute = AsyncMock()
    connection.fetchrow = AsyncMock(return_value={"count": 3, "followers": 2, "following": 1, "follower": "x"})
    return connection


@pytest.fixture
async def store(conn, monkeypatch):
    pool = MagicMock()
    pool.acquire = MagicMock(return_value=MagicMock(__aenter__=AsyncMock(return_value=conn),
                                                    __aexit__=AsyncMock(return_value=False)))
    monkeypatch.setattr(actor_accounts, "init_pool", AsyncMock(return_value=pool))
    init, storage = actor_accounts.counting_storage("organization_account")
    await init({})
    return await storage()


def flat(sql):
    return re.sub(r"\s+", " ", sql).strip()


def queried(conn):
    return flat(conn.fetchrow.await_args.args[0])


async def test_the_tables_live_in_the_schema_they_are_given(store, conn):
    await store.ensure_schema()

    assert [flat(call.args[0]).split(" (")[0] for call in conn.execute.await_args_list] == [
        "CREATE UNLOGGED TABLE IF NOT EXISTS organization_account.edges",
        "CREATE UNLOGGED TABLE IF NOT EXISTS organization_account.statuses"]


async def test_an_edge_reports_whether_it_is_new(store, conn):
    assert await store.add_edge("a", "b")
    assert "INSERT INTO organization_account.edges" in queried(conn)

    conn.fetchrow.return_value = None
    assert not await store.add_edge("a", "b")


async def test_a_removed_edge_reports_whether_it_was_there(store, conn):
    assert await store.remove_edge("a", "b")
    assert "DELETE FROM organization_account.edges WHERE follower = $1 AND following = $2" in queried(conn)


async def test_both_counts_come_from_one_query(store, conn):
    assert await store.count_follows("https://profed.example/actors/amce_") == (2, 1)
    assert "FROM organization_account.edges WHERE follower = $1 OR following = $1" in queried(conn)


async def test_a_single_count(store, conn):
    assert (await store.count_followers("u"), await store.count_following("u"), await store.count_statuses("u")) == (
        3, 3, 3)


async def test_a_status_reports_whether_it_is_new(store, conn):
    assert await store.add_status("amce_", "n1")
    assert "INSERT INTO organization_account.statuses" in queried(conn)
    assert await store.remove_status("amce_", "n1")
    assert "DELETE FROM organization_account.statuses" in queried(conn)


async def test_an_uninitialised_storage_names_its_schema():
    init, storage = actor_accounts.counting_storage("person_account")

    with pytest.raises(RuntimeError, match="person_account"):
        await storage()

