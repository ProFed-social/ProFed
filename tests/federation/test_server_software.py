# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import re
from unittest.mock import AsyncMock, MagicMock

import pytest

from profed.core.readiness import NotReady
from profed.federation import server_software

from _fakes import configured


@pytest.fixture(autouse=True)
def instance():
    with configured({"profed": {"run": ""}, "web_server": {"domain": "profed.example"}}):
        yield


@pytest.fixture
def conn():
    connection = MagicMock()
    connection.execute = AsyncMock()
    connection.fetchrow = AsyncMock(return_value={"software": "mastodon"})
    return connection


@pytest.fixture
async def store(conn, monkeypatch):
    pool = MagicMock()
    pool.acquire = MagicMock(return_value=MagicMock(__aenter__=AsyncMock(return_value=conn),
                                                    __aexit__=AsyncMock(return_value=False)))
    monkeypatch.setattr(server_software, "init_pool", AsyncMock(return_value=pool))
    init, storage = server_software.software_storage("delivery_distributor")
    await init({})
    return await storage()


def flat(sql):
    return re.sub(r"\s+", " ", sql).strip()


def executed(conn):
    return flat(conn.execute.await_args.args[0]), list(conn.execute.await_args.args[1:])


def lookup(row):
    async def stored():
        return MagicMock(known=AsyncMock(return_value=row))

    return stored


async def test_the_table_lives_in_the_schema_it_is_given(store, conn):
    await store.ensure_schema()

    assert executed(conn)[0].startswith("CREATE UNLOGGED TABLE IF NOT EXISTS delivery_distributor.server_software")


async def test_a_check_replaces_what_was_known_about_a_host(store, conn):
    await store.record("social.example", "mastodon")

    sql, args = executed(conn)
    assert "INSERT INTO delivery_distributor.server_software" in sql
    assert "ON CONFLICT (host) DO UPDATE SET software = EXCLUDED.software" in sql
    assert args == ["social.example", "mastodon"]


async def test_a_lost_host_is_forgotten(store, conn):
    await store.forget("social.example")

    assert executed(conn) == ("DELETE FROM delivery_distributor.server_software WHERE host = $1", ["social.example"])


async def test_a_host_is_looked_up_by_its_name(store, conn):
    assert await store.known("social.example") == {"software": "mastodon"}
    assert flat(conn.fetchrow.await_args.args[0]) == ("SELECT software FROM delivery_distributor.server_software "
                                                      "WHERE host = $1")
    assert conn.fetchrow.await_args.args[1:] == ("social.example",)


async def test_an_uninitialised_storage_names_its_schema():
    init, storage = server_software.software_storage("api")

    with pytest.raises(NotReady, match="api"):
        await storage()


async def test_a_known_host_answers_with_its_software(fake_bus):
    assert await server_software.software_at(lookup({"software": "profed"}), "social.example") == "profed"
    assert fake_bus.topic("known_servers").published == []


async def test_a_host_without_nodeinfo_is_known_without_software(fake_bus):
    assert await server_software.software_at(lookup({"software": None}), "social.example") is None
    assert fake_bus.topic("known_servers").published == []


async def test_an_unknown_host_is_reported_for_a_check(fake_bus):
    assert await server_software.software_at(lookup(None), "social.example") is None
    assert fake_bus.topic("known_servers").published == [{"event_type": "discovered",
                                                          "object_id": "social.example",
                                                          "payload": {}}]


async def test_an_unknown_host_is_reported_once_in_a_while(fake_bus):
    await server_software.software_at(lookup(None), "social.example")
    await server_software.software_at(lookup(None), "social.example")

    assert len(fake_bus.topic("known_servers").published) == 1


async def test_this_server_runs_profed_without_looking(fake_bus):
    async def unused():
        raise AssertionError("looked up")

    assert await server_software.software_at(unused, "profed.example") == "profed"


async def test_no_host_has_no_software(fake_bus):
    async def unused():
        raise AssertionError("looked up")

    assert await server_software.software_at(unused, "") is None
    assert fake_bus.topic("known_servers").published == []


async def test_the_projection_records_checks_and_forgets_lost_hosts():
    recorded = MagicMock(ensure_schema=AsyncMock(), record=AsyncMock(), forget=AsyncMock())

    async def stored():
        return recorded

    handlers = server_software.software_handlers(stored)
    await handlers["updated"]("social.example", {"checked_at": "x", "stable_since": "x", "software": "akkoma"})
    await handlers["updated"]("plain.example", {"checked_at": "x", "stable_since": "x"})
    await handlers["lost"]("gone.example", {})

    assert [call.args for call in recorded.record.await_args_list] == [("social.example", "akkoma"),
                                                                       ("plain.example", None)]
    recorded.forget.assert_awaited_once_with("gone.example")

