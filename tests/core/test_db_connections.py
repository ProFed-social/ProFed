# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio
import logging
from unittest.mock import ANY, AsyncMock, patch

import asyncpg
import pytest

from profed.core.persistence import db_connections
from profed.core.persistence.base_storage import init_pool
from profed.core.persistence.db_connections import DatabaseUnavailable, fetch_pool, patiently, persistently
from profed.core.readiness import NotReady


@pytest.fixture(autouse=True)
def clear_pool_cache():
    db_connections._pools.clear()
    yield
    db_connections._pools.clear()


@pytest.mark.asyncio
async def test_fetch_pool_calls_create_pool():
    fake_pool = object()

    with patch("profed.core.persistence.db_connections.asyncpg.create_pool", AsyncMock(return_value=fake_pool)) as mock:
        result = await fetch_pool(host="localhost", port=5432, patience=10)

    assert result is fake_pool
    mock.assert_awaited_once_with(host="localhost", port=5432, connect=ANY, init=ANY)


@pytest.mark.asyncio
async def test_fetch_pool_reuses_pool_for_same_config():
    fake_pool = object()

    with patch("profed.core.persistence.db_connections.asyncpg.create_pool", AsyncMock(return_value=fake_pool)) as mock:
        first = await fetch_pool(host="localhost", port=5432, patience=10)
        second = await fetch_pool(host="localhost", port=5432, patience=10)

    assert first is second
    mock.assert_awaited_once()


@pytest.mark.asyncio
async def test_components_that_start_together_share_one_pool():
    opened = []

    async def opening(**settings):
        await asyncio.sleep(0)
        opened.append(settings["host"])
        return object()

    with patch("profed.core.persistence.db_connections.asyncpg.create_pool", opening):
        pools = await asyncio.gather(*(fetch_pool(host=host, patience=10)
                                       for host in ("bus", "components", "components", "bus")))

    assert sorted(opened) == ["bus", "components"]
    assert (pools[0], pools[1]) == (pools[3], pools[2])


@pytest.mark.asyncio
async def test_a_database_that_does_not_answer_holds_up_nobody_else():
    answering = asyncio.Event()

    async def opening(**settings):
        if settings["host"] == "bus":
            await answering.wait()
        return object()

    with patch("profed.core.persistence.db_connections.asyncpg.create_pool", opening):
        waiting = asyncio.create_task(fetch_pool(host="bus", patience=10))
        await asyncio.sleep(0)
        await asyncio.wait_for(fetch_pool(host="components", patience=10), 1)

        assert not waiting.done()

        answering.set()
        await waiting


@pytest.mark.asyncio
@pytest.mark.parametrize("other", [{"host": "otherserver"}, {"patience": 60}])
async def test_fetch_pool_creates_separate_pools_for_different_configs(other):
    pool_a, pool_b = object(), object()

    with patch("profed.core.persistence.db_connections.asyncpg.create_pool", AsyncMock(side_effect=[pool_a, pool_b])):
        result_a = await fetch_pool(**{"host": "localhost", "port": 5432, "patience": 10})
        result_b = await fetch_pool(**{"host": "localhost", "port": 5432, "patience": 10, **other})

    assert result_a is pool_a
    assert result_b is pool_b
    assert result_a is not result_b


@pytest.mark.asyncio
async def test_fetch_pool_key_independent_of_kwarg_order():
    fake_pool = object()

    with patch("profed.core.persistence.db_connections.asyncpg.create_pool", AsyncMock(return_value=fake_pool)) as mock:
        first = await fetch_pool(host="localhost", port=5432, patience=10)
        second = await fetch_pool(patience=10, port=5432, host="localhost")

    assert first is second
    mock.assert_awaited_once()


@pytest.mark.asyncio
async def test_the_json_codec_is_registered_once_per_connection_not_on_every_acquire():
    with patch("profed.core.persistence.db_connections.asyncpg.create_pool", AsyncMock(return_value=object())) as mock:
        await fetch_pool(host="localhost", port=5432, patience=10)

    mock.assert_awaited_once_with(host="localhost", port=5432, connect=ANY, init=db_connections._init_connection)


@pytest.mark.asyncio
async def test_a_new_connection_learns_to_read_jsonb():
    conn = AsyncMock()

    await db_connections._init_connection(conn)

    assert conn.set_type_codec.await_args.args == ("jsonb",)
    assert conn.set_type_codec.await_args.kwargs["schema"] == "pg_catalog"


@pytest.fixture
def server(monkeypatch):
    connect = AsyncMock()
    monkeypatch.setattr(asyncpg, "connect", connect)
    monkeypatch.setattr(db_connections, "pause", lambda: 0.001)

    return connect


@pytest.mark.asyncio
@pytest.mark.parametrize("trouble", [ConnectionRefusedError("nobody there"),
                                     TimeoutError(),
                                     asyncpg.ConnectionDoesNotExistError("gone"),
                                     asyncpg.TooManyConnectionsError("remaining connection slots are reserved"),
                                     asyncpg.CannotConnectNowError("the database system is starting up"),
                                     asyncpg.AdminShutdownError("terminating connection"),
                                     asyncpg.CrashShutdownError("another server process crashed")])
async def test_a_database_that_comes_back_in_time_is_waited_for(server, caplog, trouble):
    server.side_effect = [trouble, trouble, trouble, "connection"]

    with caplog.at_level(logging.WARNING):
        assert await patiently(5)("address", host="localhost") == "connection"

    assert [(called.args, called.kwargs) for called in server.await_args_list] == \
           [(("address",), {"host": "localhost"})] * 4
    [record] = caplog.records
    assert "waiting up to 5 s" in record.getMessage() and repr(trouble) in record.getMessage()


@pytest.mark.asyncio
@pytest.mark.parametrize("trouble", [asyncpg.InvalidPasswordError("wrong"), asyncpg.InvalidCatalogNameError("unknown")])
async def test_waiting_does_not_help_against_wrong_settings(server, trouble):
    server.side_effect = trouble

    with pytest.raises(type(trouble)):
        await patiently(5)()

    server.assert_awaited_once()


@pytest.mark.asyncio
async def test_nobody_waits_forever_for_a_database(server):
    server.side_effect = ConnectionRefusedError("nobody there")

    with pytest.raises(DatabaseUnavailable, match="no connection to the database within 0.05 s") as given_up:
        await patiently(0.05)()

    assert given_up.value.__cause__ is server.side_effect and isinstance(given_up.value, NotReady)


@pytest.mark.asyncio
async def test_a_server_that_does_not_even_refuse_is_given_up_too(server):
    async def silent():
        await asyncio.Event().wait()

    server.side_effect = silent

    with pytest.raises(DatabaseUnavailable):
        await asyncio.wait_for(patiently(0.05)(), 2)


@pytest.mark.asyncio
async def test_every_connection_of_a_pool_is_waited_for(server):
    config = {"host": "localhost",
              "port": "5432",
              "database": "profed",
              "user": "profed",
              "password": "secret",
              "pool_min_size": "1",
              "pool_max_size": "10",
              "connection_timeout": "0.05"}
    server.side_effect = ConnectionRefusedError("nobody there")

    with patch("profed.core.persistence.db_connections.asyncpg.create_pool", AsyncMock(return_value=object())) as mock:
        await init_pool(config)

    with pytest.raises(DatabaseUnavailable, match="within 0.05 s"):
        await mock.await_args_list[0].kwargs["connect"]()

    assert {name: value
            for name, value in mock.await_args_list[0].kwargs.items()
            if name not in ("connect", "init")} == {"host": "localhost",
                                                    "port": 5432,
                                                    "database": "profed",
                                                    "user": "profed",
                                                    "password": "secret",
                                                    "min_size": 1,
                                                    "max_size": 10}


@pytest.mark.asyncio
@pytest.mark.parametrize("trouble", [OSError("connection reset"),
                                     asyncpg.AdminShutdownError("terminating connection"),
                                     asyncpg.InterfaceError("the connection is closed"),
                                     asyncpg.InternalClientError("another operation is in progress")])
async def test_what_a_lost_connection_interrupted_is_read_again(server, trouble):
    read = AsyncMock(side_effect=[trouble, trouble, ["row"]])

    assert await persistently(read, 5) == ["row"]


@pytest.mark.asyncio
async def test_reading_is_not_tried_forever(server):
    trouble = asyncpg.InterfaceError("the connection is closed")
    read = AsyncMock(side_effect=trouble)

    with pytest.raises(asyncpg.InterfaceError) as given_up:
        await asyncio.wait_for(persistently(read, 0.05), 2)

    assert given_up.value is trouble and read.await_count > 1


@pytest.mark.asyncio
@pytest.mark.parametrize("trouble", [DatabaseUnavailable("within 10 s"), asyncpg.UndefinedTableError("no such table")])
async def test_any_other_trouble_ends_the_reading_at_once(server, trouble):
    read = AsyncMock(side_effect=trouble)

    with pytest.raises(type(trouble)):
        await persistently(read, 5)

    read.assert_awaited_once()

