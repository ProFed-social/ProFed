# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import re
from datetime import datetime, timezone

import pytest
from unittest.mock import AsyncMock, Mock
import profed.components.api.c2s.shared.media.storage as module


def moment() -> datetime:
    return datetime(2026, 12, 30, 10, tzinfo=timezone.utc)


def owner() -> module.Owner:
    return module.Owner("alice@example.com",
                        "https://example.com/actors/alice",
                        ["https://example.com/a_large"],
                        moment())


@pytest.fixture
def fake_pool():
    conn = Mock()
    conn.execute = AsyncMock()
    conn.fetchrow = AsyncMock()
    conn.fetch = AsyncMock()

    class Acquired:
        async def __aenter__(self):
            return conn

        async def __aexit__(self, *_):
            pass

    pool = Mock()
    pool.acquire = Mock(return_value=Acquired())
    backup = module._instance
    module._instance = module._Storage(pool)

    yield pool

    module._instance = backup


@pytest.mark.asyncio
async def test_get_by_source_url_returns_matching_row(fake_pool):
    row = {"file_id": "abc123",
           "url": "https://cdn.example.com/ab/abc123",
           "source_url": "https://example.com/photo.jpg",
           "content_hash": "deadbeef"}
    async with fake_pool.acquire() as conn:
        conn.fetchrow.return_value = row
    store = await module.storage()

    result = await store.get_by_source_url("https://example.com/photo.jpg")

    assert result is not None
    assert result["file_id"] == "abc123"
    assert result["content_hash"] == "deadbeef"


@pytest.mark.asyncio
async def test_get_by_source_url_returns_none_when_not_found(fake_pool):
    async with fake_pool.acquire() as conn:
        conn.fetchrow.return_value = None
    store = await module.storage()

    result = await store.get_by_source_url("https://example.com/nonexistent.jpg")

    assert result is None


@pytest.mark.asyncio
async def test_the_alt_text_is_stored_with_the_upload(fake_pool):
    async with fake_pool.acquire() as conn:
        store = await module.storage()

        await store.insert(file_id="abc123",
                           url="https://cdn.example.com/ab/abc123",
                           content_type="image/jpeg",
                           size=4711,
                           uploader="alice@example.com",
                           uploaded_at=moment(),
                           description="Ein Diagramm")

    sql, *args = conn.execute.await_args.args
    assert re.search(r"INSERT\s+INTO\s+api\.media", sql)
    assert "description" in sql
    assert "Ein Diagramm" in args


@pytest.mark.asyncio
async def test_owned_media_comes_back_for_the_uploader(fake_pool):
    rows = [{"file_id": "a",
             "url": "https://cdn.example.com/a",
             "content_type": "image/jpeg",
             "description": "Erstes",
             "width": 800,
             "height": 600}]
    async with fake_pool.acquire() as conn:
        conn.fetch.return_value = rows
    store = await module.storage()

    result = await store.owned_by(["a"], "alice@example.com")

    assert result == rows


@pytest.mark.asyncio
async def test_the_lookup_asks_for_the_uploader_as_well_as_the_ids(fake_pool):
    async with fake_pool.acquire() as conn:
        conn.fetch.return_value = []
        store = await module.storage()

        await store.owned_by(["a", "b"], "alice@example.com")

    sql, *args = conn.fetch.await_args.args
    assert re.search(r"WHERE\s+file_id\s*=\s*ANY", sql)
    assert "uploader" in sql
    assert args == [["a", "b"], "alice@example.com"]


@pytest.mark.asyncio
async def test_no_ids_means_no_query(fake_pool):
    async with fake_pool.acquire() as conn:
        store = await module.storage()

        assert await store.owned_by([], "alice@example.com") == []

    conn.fetch.assert_not_awaited()


async def asked(pool, method: str, *arguments, rows=(), row=None, **choice) -> tuple:
    async with pool.acquire() as conn:
        conn.fetch.return_value = list(rows)
        conn.fetchrow.return_value = row
        result = await getattr(await module.storage(), method)(owner(), *arguments, **choice)
        called = conn.fetch if conn.fetch.await_count else conn.fetchrow

    return result, called.await_args.args[0], list(called.await_args.args[1:])


def unspaced(sql: str) -> str:
    return re.sub(r"\s+", " ", sql)


@pytest.mark.asyncio
@pytest.mark.parametrize("method, arguments",
                         [("files", (None, 40)),
                          ("unused_files", (None, 40)),
                          ("file", ("abc",)),
                          ("totals", ()),
                          ("all_unused", ()),
                          ("only_in", ("https://example.com/notes/1",))])
async def test_every_question_is_about_the_files_and_posts_of_one_owner(fake_pool, method, arguments):
    _, sql, given = await asked(fake_pool, method, *arguments, row={})

    assert given[:4] == list(owner())
    assert re.search(r"m\.uploader = \$1\b", sql) and re.search(r"o\.actor_url = \$2\b", sql)
    assert "o.kind = 'content'" in sql
    assert ("SELECT DISTINCT substring(attachment->>'url' FROM '/([^/_]+)[^/]*$') AS file_id" in unspaced(sql) and
            "s.file_id = m.file_id" in sql)
    assert "unnest($3::text[]) AS picture" in sql and "position(m.file_id IN picture) > 0" in sql


@pytest.mark.asyncio
async def test_a_file_is_unused_when_nothing_shows_it_and_it_is_old_enough(fake_pool):
    _, sql, _ = await asked(fake_pool, "all_unused")

    assert "s.posts IS NULL AND NOT p.in_profile AS free" in unspaced(sql)
    assert "s.posts IS NULL AND NOT p.in_profile AND m.uploaded_at < $4 AS unused" in unspaced(sql)
    assert unspaced(sql).endswith("SELECT file_id, size FROM file WHERE unused")


@pytest.mark.asyncio
@pytest.mark.parametrize("method, condition", [("files", "TRUE"), ("unused_files", "unused")])
async def test_a_page_begins_after_the_last_file_of_the_page_before(fake_pool, method, condition):
    _, sql, given = await asked(fake_pool, method, module.Place(moment(), "abc"), 7)

    assert given[4:] == [moment(), "abc", 7]
    assert (f"FROM file WHERE {condition} AND ($5::timestamptz IS NULL OR "
            "(uploaded_at, file_id) < ($5::timestamptz, $6::text)) "
            "ORDER BY uploaded_at DESC, file_id DESC LIMIT $7") in unspaced(sql)


@pytest.mark.asyncio
async def test_the_first_page_has_no_place_to_begin_after(fake_pool):
    _, _, given = await asked(fake_pool, "files", None, 40)

    assert given[4:] == [None, None, 40]


@pytest.mark.asyncio
async def test_the_files_of_a_post_are_those_that_nothing_else_shows(fake_pool):
    result, sql, given = await asked(fake_pool, "only_in", "https://example.com/notes/1", rows=[{"file_id": "abc"}])

    assert (result, given[4:]) == (["abc"], ["https://example.com/notes/1"])
    assert "WHERE NOT in_profile AND jsonb_array_length(posts) = 1 AND posts->0->>'url' = $5" in unspaced(sql)


@pytest.mark.asyncio
async def test_variants_are_added_to_those_already_known(fake_pool):
    async with fake_pool.acquire() as conn:
        await (await module.storage()).add_variants("abc", ["icon"])

    sql, *given = conn.execute.await_args.args
    assert given == ["abc", ["icon"]]
    assert "SET variants = variants || $2::text[] WHERE file_id = $1" in unspaced(sql)


@pytest.mark.asyncio
@pytest.mark.parametrize("description", ["A chart", None])
async def test_a_description_replaces_the_one_before(fake_pool, description):
    async with fake_pool.acquire() as conn:
        await (await module.storage()).describe("abc", description)

    sql, *given = conn.execute.await_args.args
    assert given == ["abc", description]
    assert "UPDATE api.media SET description = $2 WHERE file_id = $1" in unspaced(sql)


@pytest.mark.asyncio
async def test_all_pictures_come_without_a_choice(fake_pool):
    _, sql, given = await asked(fake_pool, "pictures")

    assert "content_type LIKE 'image/%'" in sql
    assert "ORDER BY uploaded_at ASC, file_id ASC LIMIT $7 OFFSET $8" in unspaced(sql)
    assert given[4:] == [None, None, None, 0]


@pytest.mark.asyncio
async def test_pictures_can_be_chosen_by_their_use(fake_pool):
    _, sql, given = await asked(fake_pool,
                                "pictures",
                                in_profile=False,
                                unused=True,
                                newest_first=True,
                                limit=10,
                                offset=20)

    assert ("($5::boolean IS NULL OR in_profile = $5) AND ($6::boolean IS NULL OR unused = $6)" in unspaced(sql) and
            "ORDER BY uploaded_at DESC, file_id DESC" in unspaced(sql))
    assert given[4:] == [False, True, 10, 20]


@pytest.mark.asyncio
async def test_pictures_are_counted_by_their_use(fake_pool):
    _, sql, given = await asked(fake_pool, "picture_groups")

    assert "COUNT(*) AS files, MIN(uploaded_at) AS since FROM file WHERE content_type LIKE 'image/%'" in unspaced(sql)
    assert "GROUP BY in_profile, unused" in unspaced(sql)
    assert given[4:] == []

