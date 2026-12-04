# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest
from unittest.mock import AsyncMock, MagicMock
from profed.components.link_previews import storage as module
from profed.core.readiness import NotReady


NOTE = "https://remote.example/notes/7"

LINK = "https://news.example/a"

OTHER = "https://news.example/b"


@pytest.fixture
def fake_conn():
    conn = MagicMock()
    conn.execute = AsyncMock()
    conn.fetch = AsyncMock(return_value=[{"link_url": LINK}, {"link_url": OTHER}])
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


async def _storage(fake_pool):
    await module.init({})
    store = await module.storage()
    store.rebuild_finished()
    return store


@pytest.mark.asyncio
async def test_the_schema_holds_one_row_per_object_and_link(fake_pool, fake_conn):
    await (await _storage(fake_pool)).ensure_schema()

    statements = [call.args[0] for call in fake_conn.execute.await_args_list]
    assert any("link_previews.object_link" in s and "PRIMARY KEY (object_url, link_url)" in s for s in statements)


@pytest.mark.asyncio
async def test_replacing_the_links_removes_what_is_no_longer_there(fake_pool, fake_conn):
    await (await _storage(fake_pool)).replace_links(NOTE, [LINK])

    sql, *args = fake_conn.execute.await_args_list[0].args
    assert "DELETE FROM" in sql and "link_url <> ALL($2)" in sql
    assert args == [NOTE, [LINK]]


@pytest.mark.asyncio
async def test_replacing_the_links_adds_every_one_of_them(fake_pool, fake_conn):
    await (await _storage(fake_pool)).replace_links(NOTE, [LINK, OTHER])

    inserts = [call.args for call in fake_conn.execute.await_args_list if "INSERT INTO" in call.args[0]]
    assert [args[1:] for args in inserts] == [(NOTE, LINK), (NOTE, OTHER)]
    assert all("ON CONFLICT (object_url, link_url) DO NOTHING" in args[0] for args in inserts)


@pytest.mark.asyncio
async def test_replacing_the_links_with_none_left_clears_the_object(fake_pool, fake_conn):
    await (await _storage(fake_pool)).replace_links(NOTE, [])

    calls = fake_conn.execute.await_args_list
    assert len(calls) == 1
    assert calls[0].args[1:] == (NOTE, [])


@pytest.mark.asyncio
async def test_forgetting_an_object_takes_all_of_its_links(fake_pool, fake_conn):
    await (await _storage(fake_pool)).forget_object(NOTE)

    sql, *args = fake_conn.execute.await_args.args
    assert "DELETE FROM" in sql and "link_url" not in sql
    assert args == [NOTE]


@pytest.mark.asyncio
async def test_the_links_of_an_object_come_back_in_a_stable_order(fake_pool, fake_conn):
    links = await (await _storage(fake_pool)).links_of(NOTE)

    sql, *args = fake_conn.fetch.await_args.args
    assert "ORDER BY" in sql
    assert args == [NOTE]
    assert links == [LINK, OTHER]


@pytest.mark.asyncio
async def test_the_storage_is_not_ready_before_it_is_initialized():
    module._instance = None

    with pytest.raises(NotReady):
        await module.storage()

