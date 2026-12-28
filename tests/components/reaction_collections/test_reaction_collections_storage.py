# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest
import re
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock
from profed.components.reaction_collections.storage import ReactionCollectionsStorage


NOTE = "https://r/1"

NOW = datetime(2026, 9, 15, 12, 0, tzinfo=timezone.utc)


@pytest.fixture
def conn():
    return MagicMock(execute=AsyncMock(), fetch=AsyncMock(return_value=[]), fetchrow=AsyncMock(return_value=None))


@pytest.fixture
def store(conn):
    return ReactionCollectionsStorage(
        MagicMock(acquire=MagicMock(return_value=MagicMock(__aenter__=AsyncMock(return_value=conn),
                                                           __aexit__=AsyncMock(return_value=False)))))


def said(call) -> tuple:
    return re.sub(r"\s+", " ", call.await_args.args[0]).strip(), call.await_args.args[1:]


@pytest.mark.parametrize("table, key", [("collection", "object_url"),
                                        ("reading", "object_url"),
                                        ("claim", "object_id")])
async def test_there_is_one_collection_one_reading_and_one_claim_per_object(store, conn, table, key):
    await store.ensure_schema()

    assert any(f"reaction_collections.{table} (" in statement and f"PRIMARY KEY ({key})" in statement
               for statement in (re.sub(r"\s+", " ", call.args[0]) for call in conn.execute.await_args_list))


async def test_a_collection_is_remembered_for_its_object(store, conn):
    await store.remember(NOTE, f"{NOTE}/emojiReactions")

    sql, values = said(conn.execute)
    assert "ON CONFLICT (object_url) DO UPDATE" in sql
    assert values == (NOTE, f"{NOTE}/emojiReactions")


async def test_the_objects_with_a_known_collection_are_what_is_looked_at(store, conn):
    conn.fetch.return_value = [{"object_id": NOTE}]

    assert await store.due(NOW, timedelta(minutes=5)) == [NOTE]
    assert ("FROM reaction_collections.collection AS s LEFT JOIN "
            "reaction_collections.claim AS c ON c.object_id = s.object_url") in said(conn.fetch)[0]


async def test_a_reading_that_saw_nothing_keeps_the_digest_of_the_one_before(store, conn):
    await store.record_reading(NOTE, NOW, None)

    sql, values = said(conn.execute)
    assert "INSERT INTO reaction_collections.reading (object_url, stable_since, content_hash)" in sql
    assert "stable_since = EXCLUDED.stable_since" in sql
    assert "content_hash = COALESCE(EXCLUDED.content_hash, reading.content_hash)" in sql
    assert values == (NOTE, NOW, None)


async def test_the_reading_of_an_object_is_looked_up_by_its_object(store, conn):
    conn.fetchrow.return_value = {"object_url": NOTE, "stable_since": NOW, "content_hash": "cafe"}

    assert await store.reading_of(NOTE) == {"object_url": NOTE, "stable_since": NOW, "content_hash": "cafe"}
    assert said(conn.fetchrow) == ("SELECT object_url, stable_since, content_hash "
                                   "FROM reaction_collections.reading WHERE object_url = $1",
                                   (NOTE,))

