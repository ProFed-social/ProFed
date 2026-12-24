# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import re

import pytest
from unittest.mock import AsyncMock, Mock
from profed.components.api.c2s.shared.statuses import user_timeline


def alice():
    return "https://example.com/actors/alice"


@pytest.fixture
def fake_conn():
    conn = Mock()
    conn.execute = AsyncMock()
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
    backup = user_timeline._instance
    user_timeline._instance = user_timeline._storage(pool)

    yield pool

    user_timeline._instance = backup


@pytest.mark.asyncio
async def test_ensure_schema_creates_the_membership_table(fake_pool, fake_conn):
    await (await user_timeline.storage()).ensure_schema()

    assert fake_conn.execute.await_count == 1
    assert "CREATE UNLOGGED TABLE" in fake_conn.execute.await_args_list[0].args[0]
    assert "PRIMARY KEY (username, object_url)" in fake_conn.execute.await_args_list[0].args[0]
    assert "mastodon_id" not in fake_conn.execute.await_args_list[0].args[0]
    assert re.search(r"addressed BOOLEAN NOT NULL", fake_conn.execute.await_args_list[0].args[0])


@pytest.mark.asyncio
async def test_add_inserts_the_membership(fake_pool, fake_conn):
    await (await user_timeline.storage()).add("alice", "https://r/1", True)

    sql, *args = fake_conn.execute.await_args.args
    assert re.search(r"INSERT INTO\s+api\.user_timeline\s+\(username, object_url, addressed\)\s+"
                     r"VALUES\s+\(\$1, \$2, \$3\)",
                     sql)
    assert "ON CONFLICT (username, object_url) DO NOTHING" in sql
    assert args == ["alice", "https://r/1", True]


@pytest.mark.asyncio
async def test_remove_deletes_one_users_entry(fake_pool, fake_conn):
    await (await user_timeline.storage()).remove("alice", "https://r/1")

    sql, *args = fake_conn.execute.await_args.args
    assert re.search(r"DELETE FROM\s+api\.user_timeline\s+WHERE\s+username = \$1 AND\s+object_url = \$2$", sql)
    assert args == ["alice", "https://r/1"]


@pytest.mark.asyncio
async def test_remove_object_deletes_the_entry_for_every_user(fake_pool, fake_conn):
    await (await user_timeline.storage()).remove_object("https://r/1")

    sql, *args = fake_conn.execute.await_args.args
    assert re.search(r"DELETE FROM\s+api\.user_timeline\s+WHERE\s+object_url = \$1$", sql)
    assert args == ["https://r/1"]


@pytest.mark.asyncio
async def test_fetch_joins_resolves_filters_and_paginates(fake_pool, fake_conn):
    fake_conn.fetch.return_value = [{"mastodon_id": 102, "kind": "announce", "content": {"id": "100"}},
                                    {"mastodon_id": 100, "kind": "content", "content": {"id": "100"}}]

    result = await (await user_timeline.storage()).fetch("alice", alice(), limit=5, max_id="999")

    sql, *args = fake_conn.fetch.await_args.args
    assert "api.user_timeline AS ut ON ut.object_url = o.url" in sql
    assert "api.resolve_content(o.url)" in sql
    assert "r.content IS NOT NULL" in sql
    assert "ut.username = $1" in sql
    assert re.search(r"ORDER BY\s+o\.mastodon_id DESC", sql)
    assert args == ["alice", 5, "999", None, alice()]
    assert [row["mastodon_id"] for row in result] == [102, 100]


@pytest.mark.asyncio
async def test_the_roots_stream_carries_the_discussion_root(fake_pool):
    st = await user_timeline.storage()
    captured = {}

    async def fake_stream(sql, *args):
        captured["sql"] = sql
        captured["args"] = args
        for row in [{"mastodon_id": 7, "discussion": "d1"}]:
            yield row

    st.stream = fake_stream
    rows = [row async for row in st.roots("alice", alice(), max_depth=10)]

    assert "api.discussion_root(api.content_url(o.url), $2) AS discussion" in captured["sql"]
    assert re.search(r"JOIN\s+api\.user_timeline AS ut ON ut\.object_url = o\.url", captured["sql"])
    assert re.search(r"WHERE\s+ut\.username = \$1 AND", captured["sql"])
    assert re.search(r"ORDER BY\s+o\.mastodon_id DESC", captured["sql"])
    assert captured["args"] == ("alice", 10, [], alice())
    assert rows == [{"mastodon_id": 7, "discussion": "d1"}]


@pytest.mark.asyncio
async def test_the_roots_stream_walks_the_tree_only_once_per_entry(fake_pool):
    st = await user_timeline.storage()
    captured = {}

    async def fake_stream(sql, *args):
        captured["sql"] = sql
        for row in []:
            yield row

    st.stream = fake_stream
    [row async for row in st.roots("alice", alice(), max_depth=10)]

    assert "api.thread_root" not in captured["sql"]
    assert "booster" not in captured["sql"]
    assert captured["sql"].count("api.discussion_root") == 1


@pytest.mark.asyncio
async def test_the_roots_stream_leaves_hidden_visibilities_out(fake_pool):
    st = await user_timeline.storage()
    captured = {}

    async def fake_stream(sql, *args):
        captured["sql"] = sql
        captured["args"] = args
        for row in []:
            yield row

    st.stream = fake_stream
    [row async for row in st.roots("alice", alice(), max_depth=10, hide=("direct",))]

    assert "o.visibility::text <> ALL($3::text[])" in captured["sql"]
    assert captured["args"] == ("alice", 10, ["direct"], alice())


@pytest.mark.asyncio
async def test_fetch_also_weighs_the_post_a_boost_points_at(fake_pool, fake_conn):
    fake_conn.fetch.return_value = []

    await (await user_timeline.storage()).fetch("alice", alice())

    sql, *args = fake_conn.fetch.await_args.args
    assert "target AS t ON t.url = COALESCE(o.target_url, o.url)" in sql
    assert "t.visibility = 'public'" in sql
    assert "ta.object_url IS NOT NULL" in sql
    assert "t.visibility = 'followers' AND tf.following IS NOT NULL" in sql
    assert args[4] == alice()


@pytest.mark.asyncio
async def test_fetch_keeps_the_helper_queries_inlined(fake_pool, fake_conn):
    fake_conn.fetch.return_value = []

    await (await user_timeline.storage()).fetch("alice", alice())

    sql = fake_conn.fetch.await_args.args[0]
    assert "private_access AS NOT MATERIALIZED" in sql
    assert "follows AS NOT MATERIALIZED" in sql


@pytest.mark.asyncio
async def test_fetch_leaves_out_who_is_neither_followed_nor_addressing_the_user(fake_pool, fake_conn):
    fake_conn.fetch.return_value = []

    await (await user_timeline.storage()).fetch("alice", alice())

    assert re.search(r"\(ut\.addressed OR\s+"
                     r"o\.actor_url = \$5 OR\s+"
                     r"EXISTS \(SELECT\s+1\s+FROM\s+follows AS f\s+WHERE\s+f\.following = o\.actor_url\)\) AND",
                     fake_conn.fetch.await_args.args[0])


@pytest.mark.asyncio
async def test_the_roots_stream_leaves_out_who_is_neither_followed_nor_addressing_the_user(fake_pool):
    st = await user_timeline.storage()
    captured = {}

    async def fake_stream(sql, *args):
        captured["sql"] = sql
        for row in []:
            yield row

    st.stream = fake_stream
    [row async for row in st.roots("alice", alice())]

    assert re.search(r"AND\s+\(ut\.addressed OR\s+"
                     r"o\.actor_url = \$4 OR\s+"
                     r"EXISTS \(SELECT\s+1\s+FROM\s+api\.follows AS f\s+WHERE\s+"
                     r"f\.follower = \$4 AND\s+f\.following = o\.actor_url AND\s+f\.state = 'accepted'\)\)",
                     captured["sql"])

