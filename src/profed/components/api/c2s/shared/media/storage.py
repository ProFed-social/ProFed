# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime
from typing import NamedTuple, Optional

from profed.core.persistence.base_storage import BaseStorage, init_pool
from profed.core.readiness import NotReady


class Owner(NamedTuple):
    uploader: str
    actor_url: str
    pictures: list[str]
    unused_before: datetime


class Place(NamedTuple):
    uploaded_at: datetime
    file_id: str


def with_files(query: str) -> str:
    return f"""
        WITH
            attached AS
                (SELECT DISTINCT
                     substring(attachment->>'url' FROM '/([^/_]+)[^/]*$') AS file_id,
                     o.mastodon_id,
                     o.url,
                     o.visibility,
                     o.status->>'created_at' AS created_at
                 FROM
                     api.as_objects AS o CROSS JOIN LATERAL
                     jsonb_path_query(o.status, '$.media_attachments[*]') AS attachment
                 WHERE
                     o.actor_url = $2 AND
                     o.kind = 'content' AND
                     o.status->'media_attachments' <> '[]'::jsonb),
            shown AS
                (SELECT
                     file_id,
                     jsonb_agg(jsonb_build_object('id', mastodon_id::text,
                                                  'url', url,
                                                  'visibility', visibility,
                                                  'created_at', created_at) ORDER BY mastodon_id DESC) AS posts
                 FROM
                     attached
                 GROUP BY
                     file_id),
            file AS
                (SELECT
                     m.*,
                     COALESCE(s.posts, '[]'::jsonb) AS posts,
                     p.in_profile,
                     s.posts IS NULL AND NOT p.in_profile AS free,
                     s.posts IS NULL AND NOT p.in_profile AND m.uploaded_at < $4 AS unused
                 FROM
                     api.media AS m LEFT JOIN
                     shown AS s ON s.file_id = m.file_id CROSS JOIN LATERAL
                     (SELECT EXISTS (SELECT
                                         1
                                     FROM
                                         unnest($3::text[]) AS picture
                                     WHERE
                                         position(m.file_id IN picture) > 0) AS in_profile) AS p
                 WHERE
                     m.uploader = $1)
        {query}"""


def page_of(condition: str) -> str:
    return with_files(f"""
        SELECT
            *
        FROM
            file
        WHERE
            {condition} AND
            ($5::timestamptz IS NULL OR (uploaded_at, file_id) < ($5::timestamptz, $6::text))
        ORDER BY
            uploaded_at DESC,
            file_id DESC
        LIMIT $7""")


class _Storage(BaseStorage):
    def __init__(self, pool):
        super().__init__(pool)

    async def ensure_schema(self) -> None:
        await self.execute("""CREATE UNLOGGED TABLE IF NOT EXISTS api.media
                                  (file_id TEXT PRIMARY KEY,
                                   url TEXT NOT NULL,
                                   content_type TEXT NOT NULL,
                                   size INTEGER NOT NULL,
                                   uploader TEXT NOT NULL,
                                   source_url TEXT,
                                   content_hash TEXT,
                                   last_modified TEXT,
                                   etag TEXT,
                                   width INTEGER,
                                   height INTEGER,
                                   filename TEXT,
                                   description TEXT,
                                   uploaded_at TIMESTAMPTZ NOT NULL,
                                   variants TEXT[] NOT NULL DEFAULT '{}')""")
        await self.execute("""CREATE INDEX IF NOT EXISTS api_media_source_url
                              ON api.media (source_url)""")
        await self.execute("""CREATE INDEX IF NOT EXISTS api_media_uploader
                              ON api.media (uploader, uploaded_at DESC, file_id DESC)""")

    async def insert(self,
                     file_id: str,
                     url: str,
                     content_type: str,
                     size: int,
                     uploader: str,
                     uploaded_at: datetime,
                     source_url: str | None = None,
                     content_hash: str | None = None,
                     last_modified: str | None = None,
                     etag: str | None = None,
                     width: int | None = None,
                     height: int | None = None,
                     filename: str | None = None,
                     description: str | None = None) -> None:
        await self.execute("""INSERT INTO
                                  api.media
                                      (file_id,
                                       url,
                                       content_type,
                                       size,
                                       uploader,
                                       uploaded_at,
                                       source_url,
                                       content_hash,
                                       last_modified,
                                       etag,
                                       width,
                                       height,
                                       filename,
                                       description)
                              VALUES
                                  ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14)
                              ON CONFLICT (file_id) DO NOTHING""",
                           file_id,
                           url,
                           content_type,
                           size,
                           uploader,
                           uploaded_at,
                           source_url,
                           content_hash,
                           last_modified,
                           etag,
                           width,
                           height,
                           filename,
                           description)

    async def add_variants(self, file_id: str, variants: list[str]) -> None:
        await self.execute("""UPDATE
                                  api.media
                              SET
                                  variants = variants || $2::text[]
                              WHERE
                                  file_id = $1""",
                           file_id,
                           variants)

    async def describe(self, file_id: str, description: Optional[str]) -> None:
        await self.execute("""UPDATE
                                  api.media
                              SET
                                  description = $2
                              WHERE
                                  file_id = $1""",
                           file_id,
                           description)

    async def owned_by(self, file_ids: list[str], uploader: str) -> list[dict]:
        return await self.fetch_all("""SELECT
                                           file_id,
                                           url,
                                           content_type,
                                           description,
                                           filename,
                                           width,
                                           height
                                       FROM
                                           api.media
                                       WHERE
                                           file_id = ANY($1::text[]) AND
                                           uploader = $2""",
                                    file_ids,
                                    uploader) if file_ids else []

    async def files(self, owner: Owner, after: Optional[Place], limit: int) -> list[dict]:
        return await self.fetch_all(page_of("TRUE"), *owner, *(after or (None, None)), limit)

    async def unused_files(self, owner: Owner, after: Optional[Place], limit: int) -> list[dict]:
        return await self.fetch_all(page_of("unused"), *owner, *(after or (None, None)), limit)

    async def pictures(self,
                       owner: Owner,
                       *,
                       in_profile: Optional[bool] = None,
                       unused: Optional[bool] = None,
                       newest_first: bool = False,
                       limit: Optional[int] = None,
                       offset: int = 0) -> list[dict]:
        direction = "DESC" if newest_first else "ASC"

        return await self.fetch_all(with_files(f"""
            SELECT
                *
            FROM
                file
            WHERE
                content_type LIKE 'image/%' AND
                ($5::boolean IS NULL OR in_profile = $5) AND
                ($6::boolean IS NULL OR unused = $6)
            ORDER BY
                uploaded_at {direction},
                file_id {direction}
            LIMIT $7
            OFFSET $8"""),
                                    *owner,
                                    in_profile,
                                    unused,
                                    limit,
                                    offset)

    async def picture_groups(self, owner: Owner) -> list[dict]:
        return await self.fetch_all(with_files("""
            SELECT
                in_profile,
                unused,
                COUNT(*) AS files,
                MIN(uploaded_at) AS since
            FROM
                file
            WHERE
                content_type LIKE 'image/%'
            GROUP BY
                in_profile,
                unused"""),
                                    *owner)

    async def file(self, owner: Owner, file_id: str) -> Optional[dict]:
        return await self.fetch_one(with_files("SELECT * FROM file WHERE file_id = $5"), *owner, file_id)

    async def totals(self, owner: Owner) -> dict:
        return await self.expected_row(with_files("""
            SELECT
                COUNT(*) AS files,
                COALESCE(SUM(size), 0) AS size,
                COUNT(*) FILTER (WHERE unused) AS unused_files,
                COALESCE(SUM(size) FILTER (WHERE unused), 0) AS unused_size
            FROM
                file"""),
                                       *owner)

    async def all_unused(self, owner: Owner) -> list[dict]:
        return await self.fetch_all(with_files("SELECT file_id, size FROM file WHERE unused"), *owner)

    async def only_in(self, owner: Owner, object_url: str) -> list[str]:
        return [row["file_id"]
                for row in await self.fetch_all(with_files("""
            SELECT
                file_id
            FROM
                file
            WHERE
                NOT in_profile AND
                jsonb_array_length(posts) = 1 AND
                posts->0->>'url' = $5"""),
                                                *owner,
                                                object_url)]

    async def delete(self, file_id: str) -> None:
        await self.execute("""DELETE FROM
                                  api.media
                              WHERE
                                  file_id = $1""",
                           file_id)

    async def get_by_source_url(self, source_url: str) -> Optional[dict]:
        return await self.fetch_one("""SELECT
                                           *
                                       FROM
                                           api.media
                                       WHERE
                                           source_url = $1
                                       ORDER BY
                                           file_id DESC
                                       LIMIT 1""",
                                    source_url)


_instance: _Storage | None = None


async def init(config: dict) -> None:
    global _instance
    _instance = _Storage(await init_pool(config))


async def storage() -> _Storage:
    if _instance is None:
        raise NotReady("Media storage not initialized.")
    return _instance

