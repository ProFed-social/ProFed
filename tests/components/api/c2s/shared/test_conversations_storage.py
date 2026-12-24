# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import re
from unittest.mock import AsyncMock, Mock

import pytest

from profed.components.api.c2s.shared.conversations import storage


@pytest.fixture
def fake_conn():
    conn = Mock()
    conn.execute = AsyncMock()
    conn.fetchrow = AsyncMock()
    conn.fetch = AsyncMock()

    return conn


@pytest.fixture
def fake_pool(fake_conn):
    class AsyncContextManagerMock:
        def __init__(self, conn):
            self.conn = conn

        async def __aenter__(self):
            return self.conn

        async def __aexit__(self, exc_type, exc_val, exc_tb):
            pass
    pool = Mock()
    pool.acquire = Mock(return_value=AsyncContextManagerMock(fake_conn))
    backup = storage._instance
    storage._instance = storage._storage(pool)

    yield pool

    storage._instance = backup


@pytest.mark.asyncio
async def test_ensure_schema_creates_both_tables_and_indexes(fake_pool, fake_conn):
    await (await storage.storage()).ensure_schema()

    statements = [call.args[0] for call in fake_conn.execute.await_args_list]

    assert sum("CREATE UNLOGGED TABLE" in s for s in statements) == 2
    assert sum("CREATE INDEX" in s for s in statements) == 3
    assert any("ON api.conversations (mastodon_id)" in s for s in statements)
    assert any("api.conversations" in s for s in statements)
    assert any("api.conversation_participants" in s for s in statements)
    assert any("begin_time" in s for s in statements)


@pytest.mark.asyncio
async def test_record_stores_message_and_participants_and_skips_merge_when_nothing_merged(fake_pool, fake_conn):
    fake_conn.fetchrow.side_effect = [{"conversation_id": "root-url"}, {"merged": 0}]

    await (await storage.storage()).record("m2",
                                           "m1",
                                           "2026-01-01T00:00:02Z",
                                           "500",
                                           "https://s/alice",
                                           ["https://s/bob"])

    store_message, merge_count = fake_conn.fetchrow.await_args_list
    assert re.search(r"INSERT INTO\s+api\.conversations ", store_message.args[0])
    assert store_message.args[1:] == ("m2", "m1", "2026-01-01T00:00:02Z", "500")
    assert re.search(r"WITH\s+consolidated AS", merge_count.args[0])
    assert merge_count.args[1:] == ("m2", "root-url")

    executes = fake_conn.execute.await_args_list
    assert len(executes) == 1
    add_participants = executes[0]
    assert "unnest" in add_participants.args[0]
    assert add_participants.args[1:] == ("root-url", "m2", "2026-01-01T00:00:02Z", ["https://s/alice", "https://s/bob"])


@pytest.mark.asyncio
async def test_record_deletes_and_moves_conversations_when_something_merged(fake_pool, fake_conn):
    fake_conn.fetchrow.side_effect = [{"conversation_id": "root-url"}, {"merged": 2}]

    await (await storage.storage()).record("m2",
                                           "m1",
                                           "2026-01-01T00:00:02Z",
                                           "500",
                                           "https://s/alice",
                                           ["https://s/bob"])

    statements = [call.args[0] for call in fake_conn.execute.await_args_list]
    assert any("unnest" in s for s in statements)
    assert any("DELETE FROM api.conversation_participants" in s for s in statements)
    assert any("UPDATE api.conversations" in s for s in statements)


@pytest.mark.asyncio
async def test_conversations_of_lists_the_newest_conversation_first(fake_pool, fake_conn):
    found = [{"id": 42, "accounts": ["https://s/bob"], "last_message": "m4", "cursor": 400}]
    fake_conn.fetch.return_value = found

    result = await (await storage.storage()).conversations_of("https://s/alice", 20, "500")

    query, *args = fake_conn.fetch.await_args.args
    assert re.search(r"ORDER BY\s+talk\.cursor DESC\s+LIMIT \$2$", query)
    assert "talk.cursor < $3::numeric" in query
    assert args == ["https://s/alice", 20, "500"]
    assert result == found


@pytest.mark.asyncio
async def test_the_author_of_the_first_message_leads_the_accounts(fake_pool, fake_conn):
    await (await storage.storage()).conversations_of("https://s/alice", 20, None)

    query = fake_conn.fetch.await_args.args[0]
    assert "ORDER BY COALESCE(other.actor_url = root.actor_url, false) DESC" in query
    assert "api.as_objects AS root ON root.url = talk.conversation_id" in query
    assert "other.actor_url <> $1" in query


@pytest.mark.asyncio
async def test_a_conversation_consists_of_the_messages_that_still_exist_and_the_viewer_may_read(fake_pool, fake_conn):
    await (await storage.storage()).conversations_of("https://s/alice", 20, None)

    query = fake_conn.fetch.await_args.args[0]
    assert re.search(r"api\.as_objects AS o ON o\.url = c\.message_id LEFT JOIN\s+"
                     r"api\.private_object_access AS a ON\s+a\.object_url = o\.url AND\s+a\.actor_url = \$1\s+"
                     r"WHERE\s+me\.actor_url = \$1 AND\s+"
                     r"\(o\.visibility = 'public' OR\s+o\.actor_url = \$1 OR\s+a\.object_url IS NOT NULL\)\)",
                     query)
    assert re.search(r"max\(mastodon_id\) AS cursor,\s+"
                     r"\(array_agg\(message_id ORDER BY mastodon_id DESC\)\)\[1\] AS last_message",
                     query)


@pytest.mark.asyncio
async def test_a_conversation_is_named_after_its_first_message_or_the_oldest_one_left(fake_pool, fake_conn):
    await (await storage.storage()).conversations_of("https://s/alice", 20, None)

    assert re.search(r"COALESCE\(max\(mastodon_id\) FILTER \(WHERE message_id = conversation_id\),\s+"
                     r"min\(mastodon_id\)\) AS id",
                     fake_conn.fetch.await_args.args[0])


@pytest.mark.asyncio
async def test_messages_of_returns_the_newest_messages_first(fake_pool, fake_conn):
    fake_conn.fetch.return_value = [{"message_id": "m2"}, {"message_id": "m1"}]

    result = await (await storage.storage()).messages_of("42", "https://s/alice", 40, None)

    query, *args = fake_conn.fetch.await_args.args
    assert re.search(r"FROM\s+api\.conversations AS c", query)
    assert re.search(r"ORDER BY\s+o\.mastodon_id DESC", query)
    assert "readable AS p ON p.url = c.parent" in query
    assert "parent_content" in query
    assert args == ["42", 40, None, "https://s/alice"]
    assert [row["message_id"] for row in result] == ["m2", "m1"]


@pytest.mark.asyncio
async def test_messages_of_can_start_before_a_cursor(fake_pool, fake_conn):
    fake_conn.fetch.return_value = []

    await (await storage.storage()).messages_of("42", "https://s/alice", 40, "500")

    query, *args = fake_conn.fetch.await_args.args
    assert "o.mastodon_id < $3::numeric" in query
    assert args == ["42", 40, "500", "https://s/alice"]


@pytest.mark.asyncio
async def test_messages_of_carries_the_content_url_in_both_content_objects(fake_pool, fake_conn):
    fake_conn.fetch.return_value = []

    await (await storage.storage()).messages_of("42", "https://s/alice", 40, None)

    query = fake_conn.fetch.await_args.args[0]
    assert re.search(r"'url', o\.url,\s+'mastodon_id', o\.mastodon_id\) AS content", query)
    assert re.search(r"'url', p\.url,\s+'mastodon_id', p\.mastodon_id\)", query)


@pytest.mark.asyncio
async def test_messages_of_shows_only_what_was_written_by_or_to_the_viewer(fake_pool, fake_conn):
    fake_conn.fetch.return_value = []

    await (await storage.storage()).messages_of("42", "https://s/alice", 40, None)

    query = fake_conn.fetch.await_args.args[0]
    assert re.search(r"readable AS NOT MATERIALIZED\s+\(SELECT\s+o\.\*\s+FROM\s+api\.as_objects AS o LEFT JOIN\s+"
                     r"api\.private_object_access AS a ON\s+a\.object_url = o\.url AND\s+a\.actor_url = \$4\s+"
                     r"WHERE\s+o\.visibility = 'public' OR\s+o\.actor_url = \$4 OR\s+a\.object_url IS NOT NULL\)",
                     query)
    assert "readable AS o ON o.url = c.message_id" in query


@pytest.mark.asyncio
async def test_messages_of_finds_the_conversation_by_any_message_that_ever_was_in_it(fake_pool, fake_conn):
    await (await storage.storage()).messages_of("42", "https://s/alice", 40, None)

    assert re.search(r"c\.conversation_id = \(SELECT\s+conversation_id\s+FROM\s+api\.conversations\s+"
                     r"WHERE\s+mastodon_id = \$1::numeric\)",
                     fake_conn.fetch.await_args.args[0])


@pytest.mark.asyncio
async def test_a_message_quotes_only_what_is_not_the_beginning_of_the_conversation(fake_pool, fake_conn):
    await (await storage.storage()).messages_of("42", "https://s/alice", 40, None)

    assert re.search(r"CASE WHEN p\.url IS NULL OR c\.parent = c\.conversation_id OR p\.mastodon_id = \$1::numeric "
                     r"THEN NULL",
                     fake_conn.fetch.await_args.args[0])


@pytest.mark.asyncio
async def test_recipients_for_resolves_the_conversation_from_the_replied_to_message(fake_pool, fake_conn):
    fake_conn.fetch.return_value = [{"actor_url": "https://s/bob"}, {"actor_url": "https://s/carol"}]

    result = await (await storage.storage()).recipients_for("https://s/m2", "https://s/alice")

    query = fake_conn.fetch.await_args.args[0]
    assert "api.conversations AS msg" in query
    assert "other.conversation_id = msg.conversation_id" in query
    assert "msg.message_id = $1" in query
    assert fake_conn.fetch.await_args.args[1] == "https://s/m2"
    assert fake_conn.fetch.await_args.args[2] == "https://s/alice"
    assert result == ["https://s/bob", "https://s/carol"]

