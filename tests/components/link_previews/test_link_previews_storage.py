# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock
from profed.components.link_previews import storage as module
from profed.core.readiness import NotReady


NOTE = "https://remote.example/notes/7"

LINK = "https://news.example/a"

OTHER = "https://news.example/b"

NOW = datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc)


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


@pytest.mark.asyncio
async def test_the_schema_holds_one_preview_and_one_claim_per_link(fake_pool, fake_conn):
    await (await _storage(fake_pool)).ensure_schema()

    statements = [call.args[0] for call in fake_conn.execute.await_args_list]
    assert any("link_previews.preview" in s and "PRIMARY KEY (link_url)" in s for s in statements)
    assert any("link_previews.claim" in s and "PRIMARY KEY (link_url)" in s for s in statements)
    assert any("claim_due" in s and "next_due_at" in s for s in statements)
    assert any("object_link_by_link" in s and "(link_url)" in s for s in statements)


@pytest.mark.asyncio
async def test_a_recorded_preview_carries_its_card_as_an_object(fake_pool, fake_conn):
    card = {"type": "link", "title": "T"}
    await (await _storage(fake_pool)).record_preview(LINK, "fetched", card, NOW, NOW, "Mon, 01 Dec 2026", '"a"', "h")

    sql, *args = fake_conn.execute.await_args.args
    assert "INSERT INTO" in sql and "ON CONFLICT (link_url) DO UPDATE" in sql
    assert args == [LINK, "fetched", card, NOW, NOW, "Mon, 01 Dec 2026", '"a"', "h"]


@pytest.mark.asyncio
async def test_the_preview_table_knows_nothing_about_the_schedule(fake_pool, fake_conn):
    await (await _storage(fake_pool)).record_preview(LINK, "absent", None, NOW, NOW, None, None, None)

    sql = fake_conn.execute.await_args.args[0]
    assert "next_due_at" not in sql
    assert "failures" not in sql


@pytest.mark.asyncio
async def test_a_forgotten_preview_is_deleted_by_its_link(fake_pool, fake_conn):
    await (await _storage(fake_pool)).forget_preview(LINK)

    sql, *args = fake_conn.execute.await_args.args
    assert "DELETE FROM" in sql and "link_previews.preview" in sql
    assert args == [LINK]


@pytest.mark.asyncio
async def test_the_preview_of_a_link_is_read_by_its_link(fake_pool, fake_conn):
    fake_conn.fetchrow = AsyncMock(return_value={"link_url": LINK})

    assert await (await _storage(fake_pool)).preview_of(LINK) == {"link_url": LINK}

    sql, *args = fake_conn.fetchrow.await_args.args
    assert "link_previews.preview" in sql and "stable_since" in sql
    assert "next_due_at" not in sql
    assert args == [LINK]


@pytest.mark.asyncio
async def test_a_claim_replaces_the_one_before_it(fake_pool, fake_conn):
    await (await _storage(fake_pool)).record_resolution(LINK, 1, 2, "attempting", NOW, None)

    sql, *args = fake_conn.execute.await_args.args
    assert "ON CONFLICT (link_url) DO UPDATE" in sql
    assert args == [LINK, 1, 2, "attempting", NOW, None]


@pytest.mark.asyncio
async def test_a_result_carries_the_next_turn_of_the_link(fake_pool, fake_conn):
    await (await _storage(fake_pool)).record_resolution(LINK, 1, 2, "failed", NOW, NOW)

    sql, *args = fake_conn.execute.await_args.args
    assert "$6::timestamptz" in sql
    assert args == [LINK, 1, 2, "failed", NOW, NOW]


@pytest.mark.asyncio
async def test_the_times_of_a_claim_carry_their_type(fake_pool, fake_conn):
    await (await _storage(fake_pool)).record_resolution(LINK, 1, 2, "attempting", NOW, None)

    sql = fake_conn.execute.await_args.args[0]
    assert "CASE WHEN $4 = 'attempting' THEN $5::timestamptz END" in sql
    assert "CASE WHEN $4 <> 'attempting' THEN $5::timestamptz END" in sql


@pytest.mark.asyncio
async def test_the_times_of_a_claim_belong_to_their_cycle(fake_pool, fake_conn):
    await (await _storage(fake_pool)).record_resolution(LINK, 1, 2, "attempting", NOW, None)

    sql = " ".join(fake_conn.execute.await_args.args[0].split())
    assert "WHEN claim.cycle = EXCLUDED.cycle THEN COALESCE(claim.first_attempt_at," in sql
    assert "WHEN claim.cycle = EXCLUDED.cycle THEN COALESCE(EXCLUDED.attempted_at, claim.attempted_at)" in sql
    assert "WHEN claim.cycle = EXCLUDED.cycle THEN COALESCE(EXCLUDED.settled_at, claim.settled_at)" in sql
    assert "WHEN claim.cycle = EXCLUDED.cycle THEN COALESCE(EXCLUDED.next_due_at, claim.next_due_at)" in sql
    assert sql.count("ELSE EXCLUDED.") == 4


@pytest.mark.asyncio
async def test_the_claim_of_a_link_is_read_by_its_link(fake_pool, fake_conn):
    fake_conn.fetchrow = AsyncMock(return_value={"link_url": LINK, "cycle": 0, "attempt": 0, "attempted_at": NOW})

    assert (await (await _storage(fake_pool)).claim_of(LINK))["cycle"] == 0

    sql, *args = fake_conn.fetchrow.await_args.args
    assert "link_previews.claim" in sql
    assert args == [LINK]


@pytest.mark.asyncio
async def test_a_link_nobody_links_any_more_is_orphaned(fake_pool, fake_conn):
    fake_conn.fetch = AsyncMock(return_value=[])

    await (await _storage(fake_pool)).orphaned()

    sql = fake_conn.fetch.await_args.args[0]
    assert "link_previews.preview AS p LEFT JOIN" in sql
    assert "l.link_url IS NULL" in sql


@pytest.mark.asyncio
async def test_due_links_come_from_the_claims_of_the_links_that_are_still_there(fake_pool, fake_conn):
    fake_conn.fetch = AsyncMock(return_value=[])

    await (await _storage(fake_pool)).due(NOW, timedelta(minutes=5))

    sql, *args = fake_conn.fetch.await_args.args
    assert "SELECT DISTINCT" in sql
    assert "link_previews.object_link AS l LEFT JOIN" in sql and "link_previews.claim AS c" in sql
    assert "c.link_url IS NULL" in sql
    assert args == [NOW, timedelta(minutes=5)]


@pytest.mark.asyncio
async def test_a_link_somebody_is_looking_at_is_due_again_only_after_the_lease(fake_pool, fake_conn):
    fake_conn.fetch = AsyncMock(return_value=[])

    await (await _storage(fake_pool)).due(NOW, timedelta(minutes=5))

    sql = " ".join(fake_conn.fetch.await_args.args[0].split())
    assert "c.state = 'attempting' AND c.attempted_at <= $1::timestamptz - $2::interval" in sql


@pytest.mark.asyncio
async def test_a_result_without_a_next_turn_is_due_at_once(fake_pool, fake_conn):
    fake_conn.fetch = AsyncMock(return_value=[])

    await (await _storage(fake_pool)).due(NOW, timedelta(minutes=5))

    sql = " ".join(fake_conn.fetch.await_args.args[0].split())
    assert "COALESCE(c.next_due_at, $1::timestamptz) <= $1::timestamptz" in sql

