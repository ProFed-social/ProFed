# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from typing import Optional
from profed.core.persistence.base_storage import BaseStorage, init_pool
from profed.core.readiness import NotReady


class _Storage(BaseStorage):
    def __init__(self, pool):
        super().__init__(pool)

    async def ensure_schema(self) -> None:
        await self.execute("""CREATE UNLOGGED TABLE IF NOT EXISTS
                              api.media (file_id TEXT PRIMARY KEY,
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
                                         description TEXT)""")
        await self.execute("""CREATE INDEX IF NOT EXISTS
                              api_media_source_url ON api.media (source_url)""")

    async def insert(self,
                     file_id: str,
                     url: str,
                     content_type: str,
                     size: int,
                     uploader: str,
                     source_url: str | None = None,
                     content_hash: str | None = None,
                     last_modified: str | None = None,
                     etag: str | None = None,
                     width: int | None = None,
                     height: int | None = None,
                     filename: str | None = None,
                     description: str | None = None) -> None:
        await self.execute("""INSERT INTO api.media
                                      (file_id,
                                       url,
                                       content_type,
                                       size,
                                       uploader,
                                       source_url,
                                       content_hash,
                                       last_modified,
                                       etag,
                                       width,
                                       height,
                                       filename,
                                       description)
                              VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13)
                              ON CONFLICT (file_id) DO NOTHING""",
                           file_id,
                           url,
                           content_type,
                           size,
                           uploader,
                           source_url,
                           content_hash,
                           last_modified,
                           etag,
                           width,
                           height,
                           filename,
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

    async def delete(self, file_id: str) -> None:
        await self.execute("DELETE FROM api.media WHERE file_id = $1", file_id)

    async def get_by_source_url(self, source_url: str) -> Optional[dict]:
        return await self.fetch_one("""SELECT * FROM api.media
                                       WHERE source_url = $1
                                       ORDER BY file_id DESC LIMIT 1""",
                                    source_url)


_instance: _Storage | None = None


async def init(config: dict) -> None:
    global _instance
    _instance = _Storage(await init_pool(config))


async def storage() -> _Storage:
    if _instance is None:
        raise NotReady("Media storage not initialized.")
    return _instance

