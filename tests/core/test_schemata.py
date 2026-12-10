# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest
from unittest.mock import AsyncMock, MagicMock
from profed.core.persistence import schemata as module


CONFIG = {"host": "db.example",
          "port": "5432",
          "database": "profed",
          "user": "profed",
          "password": "secret",
          "pool_min_size": "1",
          "pool_max_size": "60"}


@pytest.fixture
def fake_pool(monkeypatch):
    conn = MagicMock()
    conn.execute = AsyncMock()
    pool = MagicMock()
    pool.acquire = MagicMock(return_value=MagicMock(__aenter__=AsyncMock(return_value=conn),
                                                    __aexit__=AsyncMock(return_value=False)))
    fetch = AsyncMock(return_value=pool)
    monkeypatch.setattr(module, "fetch_pool", fetch)
    return (conn, fetch)


def _statements(conn):
    return [call.args[0] for call in conn.execute.await_args_list]


@pytest.mark.asyncio
async def test_a_component_schema_is_thrown_away_and_built_again(fake_pool):
    conn, _ = fake_pool

    await module.reset_schemata(["known_servers"], dict(CONFIG))

    assert _statements(conn) == ["DROP SCHEMA IF EXISTS known_servers CASCADE", "CREATE SCHEMA known_servers"]


@pytest.mark.asyncio
async def test_every_schema_a_component_uses_is_reset(fake_pool):
    conn, _ = fake_pool

    await module.reset_schemata(["api", "user_person"], dict(CONFIG))

    assert _statements(conn) == ["DROP SCHEMA IF EXISTS api CASCADE",
                                 "CREATE SCHEMA api",
                                 "DROP SCHEMA IF EXISTS user_person CASCADE",
                                 "CREATE SCHEMA user_person"]


@pytest.mark.asyncio
async def test_a_component_without_schemata_touches_the_database_not_at_all(fake_pool):
    conn, fetch = fake_pool

    await module.reset_schemata([], dict(CONFIG))

    assert _statements(conn) == []
    assert fetch.await_args_list == []


@pytest.mark.asyncio
async def test_the_pool_is_asked_for_with_the_configured_database(fake_pool):
    _, fetch = fake_pool

    await module.reset_schemata(["api"], dict(CONFIG))

    assert fetch.await_args.kwargs["database"] == "profed"
    assert fetch.await_args.kwargs["port"] == 5432
    assert fetch.await_args.kwargs["max_size"] == 60

