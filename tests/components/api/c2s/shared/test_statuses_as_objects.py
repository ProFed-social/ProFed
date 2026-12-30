# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import re

import pytest
from unittest.mock import AsyncMock, Mock
from profed.components.api.c2s.shared.statuses import as_objects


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
    backup = as_objects._instance
    as_objects._instance = as_objects._storage(pool)

    yield pool

    as_objects._instance = backup


@pytest.mark.asyncio
async def test_ensure_schema_creates_table_function_view_and_compression_function(fake_pool, fake_conn):
    await (await as_objects.storage()).ensure_schema()

    statements = [call.args[0] for call in fake_conn.execute.await_args_list]

    assert fake_conn.execute.await_count == 31
    assert any("CREATE UNLOGGED TABLE" in s for s in statements)
    assert any("CREATE TYPE api.visibility AS ENUM ('public', 'followers', 'direct')" in s for s in statements)
    assert any("api.as_objects" in s and "visibility    api.visibility NOT NULL" in s for s in statements)
    assert any("CREATE UNLOGGED TABLE IF NOT EXISTS api.private_object_access" in s for s in statements)
    assert any("CREATE OR REPLACE FUNCTION api.resolve_content(start_url TEXT)" in s for s in statements)
    assert any("CREATE OR REPLACE VIEW api.reblog_compression" in s and "LEAST(b.mastodon_id, c.mastodon_id)" in s
               for s in statements)
    assert any("CREATE TYPE api.reblog_compression_kind AS ENUM" in s for s in statements)
    assert not any("EXCEPTION WHEN duplicate_object" in s for s in statements)
    assert any("api.compress_reblogs(kind" in s and "RETURNS int LANGUAGE plpgsql" in s for s in statements)
    assert any("CREATE OR REPLACE FUNCTION api.ancestor_chain" in s and
               "NOT break_on_author OR p.actor_url = c.actor_url" in s
               for s in statements)
    assert any("CREATE OR REPLACE FUNCTION api.find_root" in s for s in statements)
    assert any("CREATE OR REPLACE FUNCTION api.thread_root" in s and
               "api.find_root(start_url, max_depth, true)" in s
               for s in statements)
    assert any("CREATE OR REPLACE FUNCTION api.discussion_root" in s and
               "api.find_root(start_url, max_depth, false)" in s
               for s in statements)
    assert any("CREATE OR REPLACE FUNCTION api.content_url(start_url TEXT)" in s for s in statements)
    assert any("CREATE UNLOGGED TABLE IF NOT EXISTS api.boosts" in s and "PRIMARY KEY (announce_url)" in s
               for s in statements)
    assert any("CREATE UNLOGGED TABLE IF NOT EXISTS api.boost_counts" in s and "PRIMARY KEY (object_url)" in s
               for s in statements)
    assert any("CREATE OR REPLACE FUNCTION api.store_object" in s for s in statements)
    assert any("CREATE OR REPLACE FUNCTION api.delete_object" in s for s in statements)
    assert any("CREATE OR REPLACE FUNCTION api.refresh_boosts(object_urls TEXT[])" in s for s in statements)
    assert any("CREATE OR REPLACE FUNCTION api.refresh_edges(object_urls TEXT[])" in s for s in statements)
    assert any(re.search(r"ON api\.as_objects \(actor_url\)\s+WHERE status->'media_attachments' <> '\[\]'::jsonb", s)
               for s in statements)


@pytest.mark.asyncio
async def test_ensure_schema_creates_every_object_before_the_statement_using_it(fake_pool, fake_conn):
    await (await as_objects.storage()).ensure_schema()

    statements = [call.args[0] for call in fake_conn.execute.await_args_list]
    created = {}
    for position, statement in enumerate(statements):
        for name in re.findall(r"CREATE (?:OR REPLACE )?(?:UNIQUE )?(?:TABLE|VIEW|FUNCTION|TYPE)"
                               r"(?: IF NOT EXISTS)?\s+(api\.\w+)",
                               statement):
            created.setdefault(name, position)

    for position, statement in enumerate(statements):
        for name in set(re.findall(r"api\.\w+", statement)) & set(created):
            assert created[name] <= position, f"{name} is used at {position} but created at {created[name]}"


@pytest.mark.asyncio
async def test_ensure_schema_indexes_the_boost_lookups(fake_pool, fake_conn):
    await (await as_objects.storage()).ensure_schema()

    statements = [call.args[0] for call in fake_conn.execute.await_args_list]

    assert any("as_objects_target_idx" in s and "ON api.as_objects (target_url)" in s for s in statements)
    assert any("as_objects_reply_idx" in s and "ON api.as_objects ((status->>'in_reply_to_id'))" in s
               for s in statements)
    assert any("boosts_object_actor_idx" in s and "ON api.boosts (object_url," in s for s in statements)
    assert not any("boosts_object_actor_idx" in s and "UNIQUE" in s for s in statements)


@pytest.mark.asyncio
async def test_refresh_boosts_keeps_one_row_per_actor_and_object(fake_pool, fake_conn):
    await (await as_objects.storage()).ensure_schema()

    statements = [call.args[0] for call in fake_conn.execute.await_args_list]
    body = next(s for s in statements if "CREATE OR REPLACE FUNCTION api.refresh_boosts" in s)

    assert "SELECT DISTINCT ON (o.actor_url, o.target_url)" in body
    assert "o.kind = 'announce'" in body
    assert "n.kind = 'content'" in body
    assert any("boosts_actor_object_uniq" in s and "ON api.boosts (actor_url, object_url)" in s for s in statements)


@pytest.mark.asyncio
async def test_refresh_boosts_drops_what_the_source_no_longer_holds(fake_pool, fake_conn):
    await (await as_objects.storage()).ensure_schema()

    body = next(s for s in [call.args[0] for call in fake_conn.execute.await_args_list]
                if "CREATE OR REPLACE FUNCTION api.refresh_boosts" in s)

    assert "DELETE FROM\n                    api.boosts AS b" in body
    assert "v.url = b.announce_url" in body
    assert "SET\n                        n_of_boosts = EXCLUDED.n_of_boosts" in body


def _function_body(statements, name):
    return next(s for s in statements if f"CREATE OR REPLACE FUNCTION {name}(start_url TEXT)" in s)


@pytest.mark.asyncio
async def test_resolve_content_joins_a_single_hop_and_returns_the_content_url(fake_pool, fake_conn):
    await (await as_objects.storage()).ensure_schema()

    body = _function_body([call.args[0] for call in fake_conn.execute.await_args_list], "api.resolve_content")

    assert "'mastodon_id', t.mastodon_id)" in body
    assert "api.as_objects AS t ON t.url = COALESCE(o.target_url, o.url)" in body
    assert "t.kind = 'content'" in body
    assert "RECURSIVE" not in body
    assert "CYCLE" not in body


@pytest.mark.asyncio
async def test_content_url_joins_a_single_hop(fake_pool, fake_conn):
    await (await as_objects.storage()).ensure_schema()

    body = _function_body([call.args[0] for call in fake_conn.execute.await_args_list], "api.content_url")

    assert "api.as_objects AS t ON t.url = COALESCE(o.target_url, o.url)" in body
    assert "t.kind = 'content'" in body
    assert "RECURSIVE" not in body
    assert "CYCLE" not in body


@pytest.mark.asyncio
async def test_upsert_hands_the_object_to_the_database(fake_pool, fake_conn):
    await (await as_objects.storage()).upsert("42", "https://r/1", "https://r/bob", {"id": "42"}, "content", None)

    sql, *args = fake_conn.execute.await_args.args
    assert re.search(r"SELECT\s+api\.store_object\(", sql)
    assert args == ["42", "https://r/1", "https://r/bob", {"id": "42"}, "content", None, None, "public", [], None]


@pytest.mark.asyncio
async def test_store_object_refreshes_the_target_of_an_edge(fake_pool, fake_conn):
    await (await as_objects.storage()).ensure_schema()

    body = next(s for s in [call.args[0] for call in fake_conn.execute.await_args_list]
                if "CREATE OR REPLACE FUNCTION api.store_object" in s)

    assert "INSERT INTO\n                    api.as_objects" in body
    assert "ON CONFLICT (url) DO NOTHING" in body
    assert "p_target_url IS NOT NULL" in body
    assert "PERFORM api.refresh_edges(" in body


@pytest.mark.asyncio
async def test_store_object_moves_a_second_object_with_the_same_number_to_the_next_free_millisecond(fake_pool,
                                                                                                    fake_conn):
    await (await as_objects.storage()).ensure_schema()

    body = next(s for s in [call.args[0] for call in fake_conn.execute.await_args_list]
                if "CREATE OR REPLACE FUNCTION api.store_object" in s)

    assert re.search(r"WHILE EXISTS \(.*o\.mastodon_id = p_mastodon_id AND\s+o\.url <> p_url\).*END LOOP;.*INSERT INTO",
                     body,
                     re.DOTALL)
    assert "p_mastodon_id := p_mastodon_id + (1 << 19);" in body


@pytest.mark.asyncio
async def test_store_object_refreshes_a_content_that_others_may_point_at(fake_pool, fake_conn):
    await (await as_objects.storage()).ensure_schema()

    body = next(s for s in [call.args[0] for call in fake_conn.execute.await_args_list]
                if "CREATE OR REPLACE FUNCTION api.store_object" in s)

    assert "p_kind = 'content'" in body


@pytest.mark.asyncio
async def test_upsert_keeps_the_target_url(fake_pool, fake_conn):
    await (await as_objects.storage()).upsert("43",
                                              "https://r/boost",
                                              "https://r/carol",
                                              {"id": "43"},
                                              "announce",
                                              "https://r/1")

    assert fake_conn.execute.await_args.args[5:8] == ("announce", "https://r/1", None)


@pytest.mark.asyncio
async def test_update_content_writes_status_and_edited_at_only(fake_pool, fake_conn):
    store = await as_objects.storage()

    await store.update_content("https://r/1", {"id": "42", "content": "neu"}, "2026-05-01T00:00:00Z")

    sql, *args = fake_conn.execute.await_args.args
    assert "UPDATE api.as_objects" in sql
    assert "mastodon_id" not in sql
    assert args == ["https://r/1", {"id": "42", "content": "neu"}, "2026-05-01T00:00:00Z"]


@pytest.mark.asyncio
async def test_update_content_keeps_the_date_that_belongs_to_the_place(fake_pool, fake_conn):
    await (await as_objects.storage()).update_content("https://r/1", {"id": "42"}, None)

    assert re.search(r"\$2::jsonb \|\| jsonb_build_object\('created_at', status -> 'created_at'\)",
                     fake_conn.execute.await_args.args[0])


@pytest.mark.asyncio
async def test_delete_hands_the_url_to_the_database(fake_pool, fake_conn):
    await (await as_objects.storage()).delete("https://r/1")

    sql, *args = fake_conn.execute.await_args.args
    assert re.search(r"SELECT\s+api\.delete_object\(", sql)
    assert args == ["https://r/1"]


@pytest.mark.asyncio
async def test_delete_object_refreshes_the_target_it_pointed_at(fake_pool, fake_conn):
    await (await as_objects.storage()).ensure_schema()

    body = next(s for s in [call.args[0] for call in fake_conn.execute.await_args_list]
                if "CREATE OR REPLACE FUNCTION api.delete_object" in s)

    assert body.index("affected := ARRAY(") < body.index("DELETE FROM")
    assert "o.target_url IS NOT NULL" in body
    assert "PERFORM api.refresh_edges(affected)" in body


@pytest.mark.asyncio
async def test_get_resolves_the_content_via_the_function(fake_pool, fake_conn):
    fake_conn.fetchrow.return_value = {"mastodon_id": 42,
                                       "url": "https://r/boost",
                                       "kind": "announce",
                                       "status": {"id": "42"},
                                       "content": {"id": "1", "content": "ziel"}}

    result = await (await as_objects.storage()).get("42")

    sql, *args = fake_conn.fetchrow.await_args.args
    assert "api.resolve_content(o.url)" in sql
    assert args == ["42", None]
    assert result["content"] == {"id": "1", "content": "ziel"}


@pytest.mark.asyncio
async def test_get_by_url_reads_like_get_but_looks_the_object_up_by_its_url(fake_pool, fake_conn):
    fake_conn.fetchrow.return_value = None
    storage = await as_objects.storage()

    await storage.get("42", "https://r/bob")
    by_id, *_ = fake_conn.fetchrow.await_args.args
    await storage.get_by_url("https://r/notes/1", "https://r/bob")
    by_url, *args = fake_conn.fetchrow.await_args.args

    assert by_url == by_id.replace("o.mastodon_id = $1::numeric", "o.url = $1")
    assert args == ["https://r/notes/1", "https://r/bob"]


@pytest.mark.asyncio
async def test_get_returns_none_when_absent(fake_pool, fake_conn):
    fake_conn.fetchrow.return_value = None
    assert await (await as_objects.storage()).get("42") is None


@pytest.mark.asyncio
async def test_fetch_by_actor_resolves_filters_unresolved_and_paginates(fake_pool, fake_conn):
    fake_conn.fetch.return_value = [{"mastodon_id": 43, "content": {"id": "x"}}]

    result = await (await as_objects.storage()).fetch_by_actor("https://r/bob", limit=5, max_id="99")

    sql, *args = fake_conn.fetch.await_args.args
    assert "CROSS JOIN LATERAL" in sql
    assert "api.resolve_content(o.url)" in sql
    assert "r.content IS NOT NULL" in sql
    assert "o.kind IN ('content', 'announce')" in sql
    assert "o.mastodon_id DESC" in sql
    assert args == ["https://r/bob", 5, "99", None, None]
    assert [row["mastodon_id"] for row in result] == [43]


async def test_mastodon_ids_for_maps_urls_to_string_ids(fake_pool, fake_conn):
    fake_conn.fetch.return_value = [{"url": "https://x/1", "mastodon_id": 11},
                                    {"url": "https://x/2", "mastodon_id": 22}]

    result = await (await as_objects.storage()).mastodon_ids_for(["https://x/1", "https://x/2"])

    sql, *args = fake_conn.fetch.await_args.args
    assert "mastodon_id" in sql
    assert "ANY($1" in sql
    assert args == [["https://x/1", "https://x/2"]]
    assert result == {"https://x/1": "11", "https://x/2": "22"}


@pytest.mark.asyncio
async def test_compress_chains_calls_the_function_for_heads_and_returns_the_count(fake_pool, fake_conn):
    fake_conn.fetchrow.return_value = {"changed": 3}

    result = await (await as_objects.storage()).compress_chains()

    assert "api.compress_reblogs('chain')" in fake_conn.fetchrow.await_args.args[0]
    assert result == 3


@pytest.mark.asyncio
async def test_compress_reblogs_refreshes_what_it_just_made_direct(fake_pool, fake_conn):
    await (await as_objects.storage()).ensure_schema()

    body = next(s for s in [call.args[0] for call in fake_conn.execute.await_args_list]
                if "api.compress_reblogs(kind" in s)

    assert "RETURNING\n                        t.url,\n                        t.target_url AS newref" in body
    assert "ARRAY(SELECT DISTINCT newref FROM upd)" in body
    assert "PERFORM api.refresh_edges(affected)" in body
    assert "RETURN moved" in body


@pytest.mark.asyncio
async def test_compress_cycles_calls_the_function_with_the_sample_size_and_returns_the_count(fake_pool, fake_conn):
    fake_conn.fetchrow.return_value = {"changed": 2}

    result = await (await as_objects.storage()).compress_cycles(10)

    sql, *args = fake_conn.fetchrow.await_args.args
    assert "api.compress_reblogs('cycle', $1)" in sql
    assert args == [10]
    assert result == 2


@pytest.mark.asyncio
async def test_compress_all_sums_the_chain_and_cycle_counts(fake_pool, fake_conn):
    fake_conn.fetchrow.side_effect = [{"changed": 3}, {"changed": 2}]

    assert await (await as_objects.storage()).compress_all(10) == 5


@pytest.mark.asyncio
async def test_thread_of_walks_same_author_replies_ordered_and_resolved(fake_pool, fake_conn):
    fake_conn.fetch.return_value = [{"url": "https://r/a1", "content": {"id": "1"}},
                                    {"url": "https://r/a2", "content": {"id": "2"}}]

    result = await (await as_objects.storage()).thread_of("https://r/a1", max_depth=10)

    sql, *args = fake_conn.fetch.await_args.args
    assert "WITH RECURSIVE thread" in sql
    assert "c.status->>'in_reply_to_id' = t.url" in sql
    assert "c.actor_url = t.actor_url" in sql
    assert "api.resolve_content(o.url)" in sql
    assert "ORDER BY" in sql and "th.sortkey" in sql
    assert args == ["https://r/a1", 10, True, None, []]
    assert [row["url"] for row in result] == ["https://r/a1", "https://r/a2"]


@pytest.mark.asyncio
async def test_thread_of_counts_a_hidden_visibility_as_not_visible(fake_pool, fake_conn):
    fake_conn.fetch.return_value = []

    await (await as_objects.storage()).thread_of("https://r/a1", max_depth=10, hide=("direct",))

    sql, *args = fake_conn.fetch.await_args.args
    assert "o.visibility::text <> ALL($5::text[]) AS visible" in sql
    assert args == ["https://r/a1", 10, True, None, ["direct"]]


@pytest.mark.asyncio
async def test_thread_of_keeps_every_row_and_only_marks_the_hidden_ones(fake_pool, fake_conn):
    fake_conn.fetch.return_value = []

    await (await as_objects.storage()).thread_of("https://r/a1", max_depth=10, hide=("direct",))

    sql, *_ = fake_conn.fetch.await_args.args
    assert sql.count("o.visibility::text <> ALL") == 1
    assert """WHERE
                NOT th.is_cycle
            ORDER BY""" in sql


@pytest.mark.asyncio
async def test_boosts_in_collects_the_announces_of_the_given_objects(fake_pool, fake_conn):
    fake_conn.fetch.return_value = [{"url": "https://r/ann", "kind": "announce"}]

    result = await (await as_objects.storage()).boosts_in(["https://r/a1", "https://r/a2"],
                                                          viewer="https://r/me",
                                                          hide=("direct",))

    sql, *args = fake_conn.fetch.await_args.args
    assert "api.boosts AS b INNER JOIN" in sql
    assert "api.as_objects AS o ON o.url = b.announce_url" in sql
    assert "b.object_url = ANY($1::text[])" in sql
    assert "api.resolve_content(o.url) AS content" in sql
    assert args == [["https://r/a1", "https://r/a2"], "https://r/me", ["direct"]]
    assert result == [{"url": "https://r/ann", "kind": "announce"}]


@pytest.mark.asyncio
async def test_boosts_in_leaves_out_what_the_viewer_may_not_see(fake_pool, fake_conn):
    fake_conn.fetch.return_value = []

    await (await as_objects.storage()).boosts_in(["https://r/a1"], viewer="https://r/me", hide=("direct",))

    sql, *_ = fake_conn.fetch.await_args.args
    assert "o.visibility = 'public'" in sql
    assert "o.visibility::text <> ALL($3::text[])" in sql
    assert """WHERE
                b.object_url = ANY($1::text[]) AND
                v.visible""" in sql


@pytest.mark.asyncio
async def test_boosts_in_counts_an_actor_once_per_object(fake_pool, fake_conn):
    fake_conn.fetch.return_value = []

    await (await as_objects.storage()).boosts_in(["https://r/a1"])

    sql, *_ = fake_conn.fetch.await_args.args
    assert "SELECT DISTINCT ON (b.actor_url, b.object_url)" in sql
    assert """ORDER BY
                b.actor_url,
                b.object_url,
                o.mastodon_id DESC""" in sql


@pytest.mark.asyncio
@pytest.mark.parametrize("ancestors, breaks_on_author", [("thread_ancestors", True), ("discussion_ancestors", False)])
async def test_only_a_thread_ends_at_another_author(fake_pool, fake_conn, ancestors, breaks_on_author):
    fake_conn.fetch.return_value = []

    await getattr(await as_objects.storage(), ancestors)("https://x/notes/5")

    assert fake_conn.fetch.await_args.args[1:] == ("https://x/notes/5", 20, breaks_on_author, None)


@pytest.mark.asyncio
async def test_discussion_of_walks_all_authors_via_break_flag(fake_pool, fake_conn):
    fake_conn.fetch.return_value = [{"url": "https://r/root", "content": {"id": "1"}}]

    await (await as_objects.storage()).discussion_of("https://r/root", max_depth=10)

    sql, *args = fake_conn.fetch.await_args.args
    assert "WITH RECURSIVE thread" in sql
    assert "NOT $3::boolean OR c.actor_url = t.actor_url" in sql
    assert args == ["https://r/root", 10, False, None, []]


@pytest.mark.asyncio
async def test_discussion_ancestors_joins_ancestor_chain_including_the_status_itself(fake_pool, fake_conn):
    fake_conn.fetch.return_value = [{"url": "https://r/root", "content": {"id": "1"}}]

    await (await as_objects.storage()).discussion_ancestors("https://r/leaf", max_depth=10)

    sql, *args = fake_conn.fetch.await_args.args
    assert "api.ancestor_chain($1, $2, $3::boolean)" in sql
    assert "a.depth > 1" not in sql
    assert re.search(r"ORDER BY\s+a\.depth DESC", sql)
    assert args == ["https://r/leaf", 10, False, None]


@pytest.mark.asyncio
async def test_discussion_ancestors_marks_what_the_viewer_may_not_see(fake_pool, fake_conn):
    fake_conn.fetch.return_value = []

    await (await as_objects.storage()).discussion_ancestors("https://r/leaf", viewer="https://example.com/actors/me")

    sql, *args = fake_conn.fetch.await_args.args
    assert "api.private_object_access" in sql
    assert "o.visibility = 'public'" in sql
    assert "pa.object_url IS NOT NULL" in sql
    assert "o.visibility = 'followers' AND f.following IS NOT NULL" in sql
    assert args[3] == "https://example.com/actors/me"


@pytest.mark.asyncio
async def test_rows_for_urls_fetches_rows_for_a_url_list(fake_pool, fake_conn):
    fake_conn.fetch.return_value = [{"url": "https://x/1", "content": {"id": "1"}}]

    await (await as_objects.storage()).rows_for_urls(["https://x/1", "https://x/2"])

    sql, *args = fake_conn.fetch.await_args.args

    assert "api.resolve_content(o.url)" in sql
    assert "o.url = ANY($1::text[])" in sql
    assert args == [["https://x/1", "https://x/2"], None]


@pytest.mark.asyncio
async def test_rows_for_urls_drops_what_the_viewer_may_not_see(fake_pool, fake_conn):
    fake_conn.fetch.return_value = []

    await (await as_objects.storage()).rows_for_urls(["https://x/1"], "https://example.com/actors/me")

    sql, *args = fake_conn.fetch.await_args.args
    assert "api.private_object_access" in sql
    assert "o.visibility = 'public'" in sql
    assert args[1] == "https://example.com/actors/me"


@pytest.mark.asyncio
async def test_rows_for_urls_also_weighs_the_post_a_boost_points_at(fake_pool, fake_conn):
    fake_conn.fetch.return_value = []

    await (await as_objects.storage()).rows_for_urls(["https://x/1"], "https://example.com/actors/me")

    sql = fake_conn.fetch.await_args.args[0]
    assert "target AS t ON t.url = COALESCE(o.target_url, o.url)" in sql
    assert "t.visibility = 'followers' AND tf.following IS NOT NULL" in sql


@pytest.mark.asyncio
async def test_url_for_author_returns_the_url_of_the_authors_own_object(fake_pool, fake_conn):
    fake_conn.fetchrow.return_value = {"url": "https://example.com/actors/alice/notes/1"}

    result = await (await as_objects.storage()).url_for_author("424242", "https://example.com/actors/alice")

    sql, *args = fake_conn.fetchrow.await_args.args
    assert "WHERE mastodon_id = $1::numeric" in sql
    assert "AND actor_url = $2" in sql
    assert args == ["424242", "https://example.com/actors/alice"]
    assert result == "https://example.com/actors/alice/notes/1"


@pytest.mark.asyncio
async def test_url_for_author_returns_none_for_a_foreign_object(fake_pool, fake_conn):
    fake_conn.fetchrow.return_value = None

    assert await (await as_objects.storage()).url_for_author("500", "https://example.com/actors/alice") is None


@pytest.mark.asyncio
async def test_boost_of_looks_the_announce_up_by_object_and_actor(fake_pool, fake_conn):
    fake_conn.fetchrow.return_value = {"announce_url": "https://x/actors/me#announce/7"}

    result = await (await as_objects.storage()).boost_of("https://x/actors/me", "https://x/notes/5")

    sql, *args = fake_conn.fetchrow.await_args.args
    assert "FROM\n                api.boosts" in sql
    assert "object_url = $1" in sql
    assert "actor_url = $2" in sql
    assert args == ["https://x/notes/5", "https://x/actors/me"]
    assert result == "https://x/actors/me#announce/7"


@pytest.mark.asyncio
async def test_boost_of_returns_none_when_the_actor_has_not_boosted(fake_pool, fake_conn):
    fake_conn.fetchrow.return_value = None

    assert await (await as_objects.storage()).boost_of("https://x/actors/me", "https://x/notes/5") is None


@pytest.mark.asyncio
async def test_boost_stats_joins_counts_and_the_viewers_own_boost(fake_pool, fake_conn):
    fake_conn.fetch.return_value = [{"object_url": "https://x/notes/5", "n_of_boosts": 3, "reblogged": True}]

    result = await (await as_objects.storage()).boost_stats(["https://x/notes/5"], "https://x/actors/me")

    sql, *args = fake_conn.fetch.await_args.args
    assert "unnest($1::text[]) AS u(object_url) LEFT JOIN" in sql
    assert "api.boost_counts AS c ON c.object_url = u.object_url" in sql
    assert "COALESCE(c.n_of_boosts, 0)" in sql
    assert "b.actor_url = $2) AS reblogged" in sql
    assert args == [["https://x/notes/5"], "https://x/actors/me"]
    assert result["https://x/notes/5"]["n_of_boosts"] == 3


@pytest.mark.asyncio
async def test_reply_counts_count_the_public_replies_of_each_post(fake_pool, fake_conn):
    fake_conn.fetch.return_value = [{"object_url": "https://x/notes/5", "n_of_replies": 3}]

    result = await (await as_objects.storage()).reply_counts(["https://x/notes/5", "https://x/notes/6"])

    sql, *args = fake_conn.fetch.await_args.args
    assert "status->>'in_reply_to_id' = ANY($1::text[]) AND" in sql
    assert "kind = 'content' AND" in sql
    assert "visibility = 'public'" in sql
    assert "GROUP BY\n                status->>'in_reply_to_id'" in sql
    assert args == [["https://x/notes/5", "https://x/notes/6"]]
    assert result == {"https://x/notes/5": 3}


@pytest.mark.asyncio
async def test_visible_among_keeps_what_the_viewer_may_see(fake_pool, fake_conn):
    fake_conn.fetch.return_value = [{"url": "https://x/notes/5"}]

    result = await (await as_objects.storage()).visible_among(["https://x/notes/5", "https://x/notes/6"],
                                                              "https://x/actors/me")

    sql, *args = fake_conn.fetch.await_args.args
    assert "o.url = ANY($1::text[]) AND" in sql
    assert "o.visibility = 'public' OR" in sql
    assert "o.actor_url IS NOT DISTINCT FROM $2 OR" in sql
    assert "a.object_url IS NOT NULL OR" in sql
    assert "(o.visibility = 'followers' AND f.follower IS NOT NULL)" in sql
    assert "f.state = 'accepted'" in sql
    assert args == [["https://x/notes/5", "https://x/notes/6"], "https://x/actors/me"]
    assert result == {"https://x/notes/5"}


@pytest.mark.asyncio
async def test_upsert_passes_the_emoji_of_a_reaction(fake_pool, fake_conn):
    await (await as_objects.storage()).upsert("44",
                                              "https://r/like",
                                              "https://r/dave",
                                              {"id": "44"},
                                              "like",
                                              "https://r/1",
                                              "\U0001F389")

    args = fake_conn.execute.await_args.args[1:]
    assert args[4:7] == ("like", "https://r/1", "\U0001F389")


@pytest.mark.asyncio
async def test_refresh_reactions_looks_only_at_reactions(fake_pool, fake_conn):
    await (await as_objects.storage()).ensure_schema()

    body = next(s for s in [call.args[0] for call in fake_conn.execute.await_args_list]
                if "CREATE OR REPLACE FUNCTION api.refresh_reactions" in s)

    assert "o.kind = 'like'" in body
    assert "o.kind = 'announce'" not in body


@pytest.mark.asyncio
async def test_ensure_schema_creates_the_reaction_tables_and_functions(fake_pool, fake_conn):
    await (await as_objects.storage()).ensure_schema()

    statements = [call.args[0] for call in fake_conn.execute.await_args_list]

    assert any("CREATE UNLOGGED TABLE IF NOT EXISTS api.reactions" in s and "PRIMARY KEY (reaction_url)" in s
               for s in statements)
    assert any("CREATE UNLOGGED TABLE IF NOT EXISTS api.reaction_counts" in s and "PRIMARY KEY (object_url, emoji)" in s
               for s in statements)
    assert any("CREATE OR REPLACE FUNCTION api.refresh_reactions(object_urls TEXT[])" in s for s in statements)
    assert any("CREATE OR REPLACE FUNCTION api.refresh_edges(object_urls TEXT[])" in s for s in statements)


@pytest.mark.asyncio
async def test_the_same_actor_cannot_react_twice_with_the_same_emoji(fake_pool, fake_conn):
    await (await as_objects.storage()).ensure_schema()

    body = next(s for s in [call.args[0] for call in fake_conn.execute.await_args_list]
                if "CREATE UNLOGGED TABLE IF NOT EXISTS api.reactions" in s)

    assert "UNIQUE (actor_url, object_url, emoji)" in body


@pytest.mark.asyncio
async def test_refresh_reactions_counts_per_object_and_emoji(fake_pool, fake_conn):
    await (await as_objects.storage()).ensure_schema()

    body = next(s for s in [call.args[0] for call in fake_conn.execute.await_args_list]
                if "CREATE OR REPLACE FUNCTION api.refresh_reactions" in s)

    assert "GROUP BY\n                    object_url,\n                    emoji" in body
    assert "SET\n                        n_of_reactions = EXCLUDED.n_of_reactions" in body


@pytest.mark.asyncio
async def test_refresh_reactions_drops_counts_that_no_longer_have_a_reaction(fake_pool, fake_conn):
    await (await as_objects.storage()).ensure_schema()

    body = next(s for s in [call.args[0] for call in fake_conn.execute.await_args_list]
                if "CREATE OR REPLACE FUNCTION api.refresh_reactions" in s)

    assert "DELETE FROM\n                    api.reaction_counts AS c" in body
    assert "v.object_url = c.object_url AND" in body
    assert "SELECT DISTINCT ON (o.actor_url, o.target_url, o.emoji)" in body


@pytest.mark.asyncio
async def test_ensure_schema_indexes_the_reaction_lookups(fake_pool, fake_conn):
    await (await as_objects.storage()).ensure_schema()

    statements = [call.args[0] for call in fake_conn.execute.await_args_list]

    assert any("reactions_object_actor_idx" in s and "ON api.reactions (object_url," in s for s in statements)


@pytest.mark.asyncio
async def test_sweep_orphans_removes_counters_whose_object_is_gone(fake_pool, fake_conn):
    fake_conn.fetchrow.return_value = {"swept": 2}

    result = await (await as_objects.storage()).sweep_orphans()

    sql, *args = fake_conn.fetchrow.await_args.args
    assert "NOT EXISTS (SELECT 1" in sql
    assert "FROM api.as_objects AS o" in sql
    assert "WHERE o.url = c.object_url" in sql
    assert args == []
    assert result == 8


@pytest.mark.asyncio
async def test_sweep_orphans_clears_all_four_counter_tables(fake_pool, fake_conn):
    fake_conn.fetchrow.return_value = {"swept": 0}

    await (await as_objects.storage()).sweep_orphans()

    swept = [call.args[0] for call in fake_conn.fetchrow.await_args_list]

    for table in ("api.boosts", "api.boost_counts", "api.reactions", "api.reaction_counts"):
        assert any(f"DELETE FROM {table} AS c" in sql for sql in swept)


@pytest.mark.asyncio
async def test_own_reaction_looks_the_reaction_up_by_object_and_actor(fake_pool, fake_conn):
    fake_conn.fetchrow.return_value = {"reaction_url": "https://x/actors/me#like/7", "emoji": "🎉"}

    result = await (await as_objects.storage()).own_reaction("https://x/actors/me", "https://x/notes/5")

    sql, *args = fake_conn.fetchrow.await_args.args
    assert "FROM\n                api.reactions" in sql
    assert "object_url = $1" in sql
    assert "actor_url = $2" in sql
    assert args == ["https://x/notes/5", "https://x/actors/me"]
    assert result == {"reaction_url": "https://x/actors/me#like/7", "emoji": "🎉"}


@pytest.mark.asyncio
async def test_own_reaction_returns_none_when_the_actor_has_not_reacted(fake_pool, fake_conn):
    fake_conn.fetchrow.return_value = None

    assert await (await as_objects.storage()).own_reaction("https://x/actors/me", "https://x/notes/5") is None


@pytest.mark.asyncio
async def test_reaction_stats_sums_the_counts_over_all_emoji(fake_pool, fake_conn):
    fake_conn.fetch.return_value = [{"object_url": "https://x/notes/5", "n_of_reactions": 8, "reacted": True}]

    result = await (await as_objects.storage()).reaction_stats(["https://x/notes/5"], "https://x/actors/me")

    sql, *args = fake_conn.fetch.await_args.args
    assert "COALESCE(SUM(c.n_of_reactions), 0)::int" in sql
    assert "api.reaction_counts AS c ON c.object_url = u.object_url" in sql
    assert "GROUP BY" in sql
    assert args == [["https://x/notes/5"], "https://x/actors/me"]
    assert result["https://x/notes/5"]["n_of_reactions"] == 8


@pytest.mark.asyncio
async def test_reaction_stats_marks_the_viewers_own_reaction(fake_pool, fake_conn):
    fake_conn.fetch.return_value = []

    await (await as_objects.storage()).reaction_stats(["https://x/notes/5"], "https://x/actors/me")

    sql = fake_conn.fetch.await_args.args[0]
    assert "FROM api.reactions AS r" in sql
    assert "r.actor_url = $2) AS reacted" in sql


@pytest.mark.asyncio
async def test_reaction_breakdown_returns_one_row_per_emoji(fake_pool, fake_conn):
    fake_conn.fetch.return_value = [{"object_url": "https://x/notes/5", "emoji": "🎉",
                                     "n_of_reactions": 2, "reacted": True},
                                    {"object_url": "https://x/notes/5", "emoji": "",
                                     "n_of_reactions": 1, "reacted": False}]

    result = await (await as_objects.storage()).reaction_breakdown(["https://x/notes/5"], "https://x/actors/me")

    sql, *args = fake_conn.fetch.await_args.args
    assert "FROM\n                api.reaction_counts AS c" in sql
    assert "c.object_url = ANY($1::text[])" in sql
    assert "r.actor_url = $2) AS reacted" in sql
    assert args == [["https://x/notes/5"], "https://x/actors/me"]
    assert [row["emoji"] for row in result["https://x/notes/5"]] == ["🎉", ""]


@pytest.mark.asyncio
async def test_reaction_breakdown_skips_emptied_counters(fake_pool, fake_conn):
    fake_conn.fetch.return_value = []

    await (await as_objects.storage()).reaction_breakdown(["https://x/notes/5"], None)

    assert "c.n_of_reactions > 0" in fake_conn.fetch.await_args.args[0]


@pytest.mark.asyncio
async def test_reaction_counts_of_groups_by_emoji(fake_pool, fake_conn):
    fake_conn.fetch.return_value = [{"emoji": "🎉", "n_of_uses": 3}, {"emoji": "🐶", "n_of_uses": 1}]

    result = await (await as_objects.storage()).reaction_counts_of("https://x/actors/me")

    sql, *args = fake_conn.fetch.await_args.args
    assert "FROM\n                api.reactions" in sql
    assert "emoji <> ''" in sql
    assert "ORDER BY\n                n_of_uses DESC, emoji" in sql
    assert args == ["https://x/actors/me"]
    assert [row["emoji"] for row in result] == ["🎉", "🐶"]


@pytest.mark.asyncio
async def test_last_toned_reaction_of_takes_the_newest(fake_pool, fake_conn):
    fake_conn.fetchrow.return_value = {"emoji": "👍🏽"}

    result = await (await as_objects.storage()).last_toned_reaction_of("https://x/actors/me")

    sql, *args = fake_conn.fetchrow.await_args.args
    assert "ORDER BY\n                o.mastodon_id DESC" in sql
    assert "LIMIT 1" in sql
    assert result == "👍🏽"


@pytest.mark.asyncio
async def test_last_toned_reaction_of_skips_untoned_reactions(fake_pool, fake_conn):
    fake_conn.fetchrow.return_value = None

    await (await as_objects.storage()).last_toned_reaction_of("https://x/actors/me")

    assert "r.emoji ~ '[\U0001F3FB-\U0001F3FF]'" in fake_conn.fetchrow.await_args.args[0]


@pytest.mark.asyncio
async def test_last_toned_reaction_of_without_any_reaction(fake_pool, fake_conn):
    fake_conn.fetchrow.return_value = None

    assert await (await as_objects.storage()).last_toned_reaction_of("https://x/actors/me") is None


@pytest.mark.asyncio
async def test_who_reacted_is_listed_newest_first_and_once_each(fake_pool, fake_conn):
    await (await as_objects.storage()).reacted_by("https://r/note", 80, None, None)

    sql, *args = fake_conn.fetch.await_args.args
    assert "api.as_objects AS o ON o.url = r.reaction_url" in sql
    assert "GROUP BY\n                r.actor_url" in sql
    assert "ORDER BY\n                max(o.mastodon_id) DESC" in sql
    assert args == ["https://r/note", 80, None, None]


@pytest.mark.asyncio
async def test_who_boosted_is_listed_newest_first(fake_pool, fake_conn):
    await (await as_objects.storage()).boosted_by("https://r/note", 80, None, None)

    sql, *args = fake_conn.fetch.await_args.args
    assert "api.as_objects AS o ON o.url = b.announce_url" in sql
    assert "ORDER BY\n                o.mastodon_id DESC" in sql
    assert args == ["https://r/note", 80, None, None]


@pytest.mark.asyncio
async def test_who_reacted_can_start_after_a_cursor(fake_pool, fake_conn):
    await (await as_objects.storage()).reacted_by("https://r/note", 80, "500", "100")

    sql, *args = fake_conn.fetch.await_args.args
    assert "max(o.mastodon_id) < $3::numeric" in sql
    assert "max(o.mastodon_id) > $4::numeric" in sql
    assert args == ["https://r/note", 80, "500", "100"]


@pytest.mark.asyncio
async def test_who_boosted_can_start_after_a_cursor(fake_pool, fake_conn):
    await (await as_objects.storage()).boosted_by("https://r/note", 80, "500", "100")

    sql = fake_conn.fetch.await_args.args[0]
    assert "o.mastodon_id < $3::numeric" in sql
    assert "o.mastodon_id > $4::numeric" in sql


@pytest.mark.asyncio
async def test_upsert_hands_over_the_visibility_and_the_recipients(fake_pool, fake_conn):
    await (await as_objects.storage()).upsert("45",
                                              "https://r/2",
                                              "https://r/bob",
                                              {"id": "45"},
                                              "content",
                                              None,
                                              visibility="direct",
                                              recipients=["https://r/carol"])

    assert fake_conn.execute.await_args.args[8:10] == ("direct", ["https://r/carol"])


@pytest.mark.asyncio
async def test_store_object_records_who_may_read_a_directed_object(fake_pool, fake_conn):
    await (await as_objects.storage()).ensure_schema()

    body = next(s for s in [call.args[0] for call in fake_conn.execute.await_args_list]
                if "CREATE OR REPLACE FUNCTION api.store_object" in s)

    assert "api.private_object_access (object_url, actor_url)" in body
    assert "p_visibility = 'direct'" in body


@pytest.mark.asyncio
async def test_get_asks_only_for_what_the_viewer_may_see(fake_pool, fake_conn):
    fake_conn.fetchrow.return_value = None

    await (await as_objects.storage()).get("42", "https://example.com/actors/alice")

    sql, *args = fake_conn.fetchrow.await_args.args
    assert "api.private_object_access" in sql
    assert "api.follows" in sql
    assert args == ["42", "https://example.com/actors/alice"]


@pytest.mark.asyncio
async def test_get_marks_a_row_the_viewer_may_not_see_instead_of_dropping_it(fake_pool, fake_conn):
    fake_conn.fetchrow.return_value = None

    await (await as_objects.storage()).get("42")

    sql = fake_conn.fetchrow.await_args.args[0]
    assert "AS visible" in sql
    assert "CASE WHEN v.visible THEN o.status END AS status" in sql
    assert re.search(r"WHERE\s+o\.mastodon_id = \$1::numeric\s*$", sql)


@pytest.mark.asyncio
async def test_get_lets_the_author_see_their_own_object(fake_pool, fake_conn):
    fake_conn.fetchrow.return_value = None

    await (await as_objects.storage()).get("42", "https://example.com/actors/alice")

    assert "o.actor_url IS NOT DISTINCT FROM $2" in fake_conn.fetchrow.await_args.args[0]


@pytest.mark.asyncio
async def test_fetch_by_actor_shows_only_what_the_viewer_may_see(fake_pool, fake_conn):
    fake_conn.fetch.return_value = []

    await (await as_objects.storage()).fetch_by_actor("https://r/bob", viewer="https://example.com/actors/alice")

    sql, *args = fake_conn.fetch.await_args.args
    assert "api.private_object_access" in sql
    assert "api.follows" in sql
    assert args[4] == "https://example.com/actors/alice"


@pytest.mark.asyncio
async def test_fetch_by_actor_shows_a_stranger_only_the_public_posts(fake_pool, fake_conn):
    fake_conn.fetch.return_value = []

    await (await as_objects.storage()).fetch_by_actor("https://r/bob")

    assert "o.visibility = 'public'" in fake_conn.fetch.await_args.args[0]
    assert fake_conn.fetch.await_args.args[5] is None


@pytest.mark.asyncio
async def test_fetch_by_actor_shows_no_direct_messages_not_even_to_their_author(fake_pool, fake_conn):
    fake_conn.fetch.return_value = []

    await (await as_objects.storage()).fetch_by_actor("https://r/bob", viewer="https://r/bob")

    sql = fake_conn.fetch.await_args.args[0]
    assert "o.visibility <> 'direct' AND" in sql
    assert sql.index("o.visibility <> 'direct' AND") < sql.index("(o.visibility = 'public' OR")


@pytest.mark.asyncio
async def test_fetch_by_actor_also_weighs_the_post_a_boost_points_at(fake_pool, fake_conn):
    fake_conn.fetch.return_value = []

    await (await as_objects.storage()).fetch_by_actor("https://r/bob", viewer="https://example.com/actors/alice")

    sql = fake_conn.fetch.await_args.args[0]
    assert "target AS t ON t.url = COALESCE(o.target_url, o.url)" in sql
    assert "t.visibility = 'public'" in sql
    assert "ta.object_url IS NOT NULL" in sql
    assert "t.visibility = 'followers' AND tf.following IS NOT NULL" in sql


@pytest.mark.asyncio
async def test_fetch_by_actor_keeps_the_helper_queries_inlined(fake_pool, fake_conn):
    fake_conn.fetch.return_value = []

    await (await as_objects.storage()).fetch_by_actor("https://r/bob")

    sql = fake_conn.fetch.await_args.args[0]
    assert "private_access AS NOT MATERIALIZED" in sql
    assert "follows AS NOT MATERIALIZED" in sql


@pytest.mark.asyncio
async def test_ensure_schema_holds_the_links_of_an_object_in_order(fake_pool, fake_conn):
    await (await as_objects.storage()).ensure_schema()

    statements = [call.args[0] for call in fake_conn.execute.await_args_list]
    table = next(s for s in statements if "CREATE UNLOGGED TABLE IF NOT EXISTS api.object_link" in s)

    assert "REFERENCES api.as_objects (url) ON DELETE CASCADE" in table
    assert "PRIMARY KEY (object_url, link_url)" in table
    assert "position   INTEGER NOT NULL" in table
    assert any("object_link_by_object" in s and "(object_url, position)" in s for s in statements)


@pytest.mark.asyncio
async def test_replacing_the_links_of_an_object_removes_what_is_no_longer_there(fake_pool, fake_conn):
    await (await as_objects.storage()).replace_links("https://x/notes/5", ["https://news.test/a"])

    sql, *args = fake_conn.execute.await_args_list[0].args
    assert "DELETE FROM" in sql and "link_url <> ALL($2)" in sql
    assert args == ["https://x/notes/5", ["https://news.test/a"]]


@pytest.mark.asyncio
async def test_the_links_of_an_object_keep_the_order_they_were_posted_in(fake_pool, fake_conn):
    await (await as_objects.storage()).replace_links("https://x/notes/5",
                                                     ["https://news.test/a", "https://news.test/b"])

    inserts = [call.args for call in fake_conn.execute.await_args_list if "INSERT INTO" in call.args[0]]

    assert [args[1:] for args in inserts] == [("https://x/notes/5", "https://news.test/a", 0),
                                              ("https://x/notes/5", "https://news.test/b", 1)]


@pytest.mark.asyncio
async def test_an_object_without_links_only_clears(fake_pool, fake_conn):
    await (await as_objects.storage()).replace_links("https://x/notes/5", [])

    assert fake_conn.execute.await_count == 1
    assert fake_conn.execute.await_args.args[1:] == ("https://x/notes/5", [])


@pytest.mark.asyncio
async def test_an_object_carries_the_cards_of_every_link_that_has_one(fake_pool, fake_conn):
    fake_conn.fetch = AsyncMock(return_value=[{"object_url": "https://x/notes/5",
                                               "cards": [{"title": "A"}, {"title": "B"}]}])

    assert await (await as_objects.storage()).cards_for(["https://x/notes/5"]) == \
        {"https://x/notes/5": [{"title": "A"}, {"title": "B"}]}

    sql, *args = fake_conn.fetch.await_args.args
    assert "array_agg(p.card ORDER BY l.position) AS cards" in sql
    assert "INNER JOIN api.link_previews" in sql
    assert "GROUP BY" in sql
    assert "DISTINCT ON" not in sql
    assert args == [["https://x/notes/5"]]

