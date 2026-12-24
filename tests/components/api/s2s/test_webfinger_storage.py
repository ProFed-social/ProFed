# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import re
from unittest.mock import AsyncMock, MagicMock

import pytest

from profed.components.api.s2s.webfinger import storage as storage_module


@pytest.fixture
def conn():
    connection = MagicMock()
    connection.execute = AsyncMock()
    connection.fetchrow = AsyncMock(return_value=None)
    return connection


@pytest.fixture
async def store(conn, monkeypatch):
    pool = MagicMock()
    pool.acquire = MagicMock(return_value=MagicMock(__aenter__=AsyncMock(return_value=conn),
                                                    __aexit__=AsyncMock(return_value=False)))
    monkeypatch.setattr(storage_module, "init_pool", AsyncMock(return_value=pool))
    init, storage = storage_module.held()
    await init({})
    return await storage()


def flat(sql):
    return re.sub(r"\s+", " ", sql).strip()


def said(call):
    return flat(call.await_args.args[0]), call.await_args.args[1:]


async def test_the_handles_are_indexed(store, conn):
    await store.ensure_schema()

    [table, index] = [flat(call.args[0]) for call in conn.execute.await_args_list]
    assert "TABLE IF NOT EXISTS api.s2s_webfinger_handles (handle TEXT PRIMARY KEY" in table
    assert "INDEX" in index and "api.s2s_webfinger_handles (username)" in index


async def test_a_new_handle_becomes_the_current_one_and_the_others_stay(store, conn):
    await store.named("4f2a_", "acme_")

    [_, former, current] = [(flat(call.args[0]), call.args[1:]) for call in conn.execute.await_args_list]
    assert former == ("UPDATE api.s2s_webfinger_handles SET current = FALSE WHERE username = $1 AND handle <> $2",
                      ("4f2a_", "acme_"))
    assert "VALUES ($1, $2, TRUE) ON CONFLICT (handle) DO UPDATE" in current[0]
    assert "SET username = EXCLUDED.username, current = TRUE" in current[0]
    assert current[1] == ("4f2a_", "acme_")


async def test_a_handle_that_passes_to_someone_else_takes_those_below_it_along(store, conn):
    await store.taken_over("9c1b_", "amce_")

    sql, values = said(conn.execute)
    assert sql.startswith("DELETE FROM api.s2s_webfinger_handles WHERE right(handle, length($2) + 1) = '.' || $2 AND")
    assert "former.handle = $2 AND former.username <> $1" in sql
    assert values == ("9c1b_", "amce_")


async def test_a_name_is_deleted_by_its_username(store, conn):
    await store.deleted("4f2a_")

    assert said(conn.execute) == ("DELETE FROM api.s2s_webfinger_handles WHERE username = $1", ("4f2a_",))


async def test_the_username_behind_a_handle_is_found(store, conn):
    conn.fetchrow.return_value = {"username": "4f2a_"}

    assert await store.username_of("amce_") == "4f2a_"
    assert said(conn.fetchrow) == ("SELECT username FROM api.s2s_webfinger_handles WHERE handle = $1", ("amce_",))


async def test_the_handle_of_a_username_is_found(store, conn):
    conn.fetchrow.return_value = {"handle": "amce_"}

    assert await store.handle_of("4f2a_") == "amce_"
    assert said(conn.fetchrow) == ("SELECT handle FROM api.s2s_webfinger_handles WHERE username = $1 AND current",
                                   ("4f2a_",))


async def test_an_unknown_name_is_nobody(store):
    assert (await store.username_of("nobody"), await store.handle_of("nobody")) == (None, None)


async def test_an_uninitialised_storage_says_so():
    init, storage = storage_module.held()

    with pytest.raises(RuntimeError, match="s2s webfinger"):
        await storage()

