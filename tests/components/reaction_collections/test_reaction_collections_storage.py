# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock
from profed.components.reaction_collections import storage as module


NOW = datetime(2026, 9, 15, 12, 0, tzinfo=timezone.utc)

CLAIM = {"object_url": "https://r/1",
         "cycle": 2,
         "attempt": 1,
         "state": "failed",
         "first_attempt_at": NOW,
         "attempted_at": NOW,
         "settled_at": NOW,
         "next_due_at": NOW + timedelta(minutes=5),
         "stable_since": NOW,
         "content_hash": "cafe"}


@pytest.fixture
def fake_conn():
    conn = MagicMock()
    conn.execute = AsyncMock()
    conn.fetch = AsyncMock(return_value=[{"object_url": "https://r/1"}])
    conn.fetchrow = AsyncMock(return_value=CLAIM)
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
    return store


@pytest.mark.asyncio
async def test_the_schema_holds_the_collections_and_the_claims(fake_pool, fake_conn):
    await (await _storage(fake_pool)).ensure_schema()

    statements = [call.args[0] for call in fake_conn.execute.await_args_list]
    assert any("reaction_collections.collection" in s and "PRIMARY KEY (object_url)" in s for s in statements)
    assert any("reaction_collections.claim" in s and "first_attempt_at" in s and "settled_at" in s
               for s in statements)


@pytest.mark.asyncio
async def test_the_claim_remembers_what_was_seen_the_last_time(fake_pool, fake_conn):
    await (await _storage(fake_pool)).ensure_schema()

    statements = [call.args[0] for call in fake_conn.execute.await_args_list]
    assert any("stable_since" in s and "content_hash" in s for s in statements)


@pytest.mark.asyncio
async def test_a_collection_is_remembered_for_its_object(fake_pool, fake_conn):
    await (await _storage(fake_pool)).remember("https://r/1", "https://r/1/emojiReactions")

    sql, *args = fake_conn.execute.await_args.args
    assert "ON CONFLICT (object_url) DO UPDATE" in sql
    assert args == ["https://r/1", "https://r/1/emojiReactions"]


@pytest.mark.asyncio
async def test_only_objects_with_a_known_collection_are_due(fake_pool, fake_conn):
    due = await (await _storage(fake_pool)).due(NOW, timedelta(minutes=5))

    sql, *args = fake_conn.fetch.await_args.args
    assert "reaction_collections.collection AS c LEFT JOIN" in sql
    assert args == [NOW, timedelta(minutes=5)]
    assert due[0]["object_url"] == "https://r/1"


@pytest.mark.asyncio
async def test_an_object_nobody_looked_at_yet_is_due(fake_pool, fake_conn):
    await (await _storage(fake_pool)).due(NOW, timedelta(minutes=5))

    assert "k.object_url IS NULL OR" in fake_conn.fetch.await_args.args[0]


@pytest.mark.asyncio
async def test_work_that_is_still_running_is_not_due(fake_pool, fake_conn):
    await (await _storage(fake_pool)).due(NOW, timedelta(minutes=5))

    sql = fake_conn.fetch.await_args.args[0]
    assert "k.state = 'attempting' AND" in sql
    assert "k.attempted_at <= $1::timestamptz - $2::interval" in sql


@pytest.mark.asyncio
async def test_an_object_is_due_again_at_its_next_turn(fake_pool, fake_conn):
    await (await _storage(fake_pool)).due(NOW, timedelta(minutes=5))

    sql = fake_conn.fetch.await_args.args[0]
    assert "COALESCE(k.next_due_at, $1::timestamptz) <= $1::timestamptz" in sql


@pytest.mark.asyncio
async def test_what_is_gone_for_good_is_never_due_again(fake_pool, fake_conn):
    await (await _storage(fake_pool)).due(NOW, timedelta(minutes=5))

    assert "'tombstone'" in fake_conn.fetch.await_args.args[0]


@pytest.mark.asyncio
async def test_the_parameters_of_due_carry_their_types(fake_pool, fake_conn):
    await (await _storage(fake_pool)).due(NOW, timedelta(minutes=5))

    sql = fake_conn.fetch.await_args.args[0]
    assert "$1 - $2" not in sql
    assert "$1::timestamptz" in sql


@pytest.mark.asyncio
async def test_the_collection_of_an_object_is_looked_up_on_its_own(fake_pool, fake_conn):
    await (await _storage(fake_pool)).collection_of("https://r/1")

    sql, *args = fake_conn.fetchrow.await_args.args
    assert "collection_url" in sql
    assert "reaction_collections.collection" in sql
    assert args == ["https://r/1"]


@pytest.mark.asyncio
async def test_the_claim_of_an_object_carries_its_round_and_what_was_seen(fake_pool, fake_conn):
    claim = await (await _storage(fake_pool)).claim_of("https://r/1")

    sql, *args = fake_conn.fetchrow.await_args.args
    assert all(column in sql for column in ("cycle", "attempt", "state", "first_attempt_at", "attempted_at",
                                            "next_due_at", "stable_since", "content_hash"))
    assert args == ["https://r/1"]
    assert (claim or {}).get("content_hash") == "cafe"


@pytest.mark.asyncio
async def test_a_state_is_recorded_with_its_round(fake_pool, fake_conn):
    await (await _storage(fake_pool)).record_resolution("https://r/1", 2, 3, "failed", NOW, None, NOW, "cafe")

    sql, *args = fake_conn.execute.await_args.args
    assert "ON CONFLICT (object_url) DO UPDATE" in sql
    assert args == ["https://r/1", 2, 3, "failed", NOW, None, NOW, "cafe"]


@pytest.mark.asyncio
async def test_a_claim_notes_when_its_attempt_started(fake_pool, fake_conn):
    await (await _storage(fake_pool)).record_resolution("https://r/1", 0, 0, "attempting", NOW, None, None, None)

    sql = fake_conn.execute.await_args.args[0]
    assert "CASE WHEN $4 = 'attempting' THEN $5::timestamptz END" in sql


@pytest.mark.asyncio
async def test_a_result_notes_when_it_was_settled(fake_pool, fake_conn):
    await (await _storage(fake_pool)).record_resolution("https://r/1", 0, 0, "succeeded", NOW, NOW, NOW, "cafe")

    sql = fake_conn.execute.await_args.args[0]
    assert "CASE WHEN $4 <> 'attempting' THEN $5::timestamptz END" in sql


@pytest.mark.asyncio
async def test_a_round_keeps_the_moment_its_first_attempt_started(fake_pool, fake_conn):
    await (await _storage(fake_pool)).record_resolution("https://r/1", 1, 1, "attempting", NOW, None, None, None)

    sql = fake_conn.execute.await_args.args[0]
    assert "COALESCE(claim.first_attempt_at," in sql
    assert "WHEN claim.cycle = EXCLUDED.cycle THEN" in sql


@pytest.mark.asyncio
async def test_what_was_seen_before_survives_a_look_that_saw_nothing_new(fake_pool, fake_conn):
    await (await _storage(fake_pool)).record_resolution("https://r/1", 1, 0, "failed", NOW, NOW, None, None)

    sql = fake_conn.execute.await_args.args[0]
    assert "stable_since     = COALESCE(EXCLUDED.stable_since, claim.stable_since)" in sql
    assert "content_hash     = COALESCE(EXCLUDED.content_hash, claim.content_hash)" in sql

