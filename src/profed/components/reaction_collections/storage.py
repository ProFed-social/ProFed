# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime
from typing import Optional
from profed.core.persistence.base_storage import init_pool
from profed.federation.claims import ClaimStorage


class ReactionCollectionsStorage(ClaimStorage):
    def __init__(self, pool):
        super().__init__(pool, schema="reaction_collections", table="collection", column="object_url")

    async def ensure_schema(self) -> None:
        await self.execute("""CREATE UNLOGGED TABLE IF NOT EXISTS reaction_collections.collection
                                  (object_url TEXT NOT NULL,
                                   collection_url TEXT NOT NULL,
                                   PRIMARY KEY (object_url))""")
        await self.execute("""CREATE UNLOGGED TABLE IF NOT EXISTS reaction_collections.reading
                                  (object_url TEXT NOT NULL,
                                   stable_since TIMESTAMPTZ NOT NULL,
                                   content_hash TEXT,
                                   PRIMARY KEY (object_url))""")
        await self.ensure_claims()

    async def remember(self, object_url: str, collection_url: str) -> None:
        await self.execute("""INSERT INTO
                                  reaction_collections.collection
                                      (object_url, collection_url)
                              VALUES
                                  ($1, $2)
                              ON CONFLICT (object_url) DO UPDATE
                                  SET
                                      collection_url = EXCLUDED.collection_url""",
                           object_url,
                           collection_url)

    async def forget(self, object_url: str) -> None:
        await self.execute("""DELETE FROM
                                  reaction_collections.collection
                              WHERE
                                  object_url = $1""",
                           object_url)

    async def record_reading(self, object_url: str, stable_since: datetime, content_hash: Optional[str]) -> None:
        await self.execute("""INSERT INTO
                                  reaction_collections.reading
                                      (object_url, stable_since, content_hash)
                              VALUES
                                  ($1, $2, $3)
                              ON CONFLICT (object_url) DO UPDATE
                                  SET
                                      stable_since = EXCLUDED.stable_since,
                                      content_hash = COALESCE(EXCLUDED.content_hash, reading.content_hash)""",
                           object_url,
                           stable_since,
                           content_hash)

    async def reading_of(self, object_url: str) -> Optional[dict]:
        return await self.fetch_one("""SELECT
                                           object_url,
                                           stable_since,
                                           content_hash
                                       FROM
                                           reaction_collections.reading
                                       WHERE
                                           object_url = $1""",
                                    object_url)


_instance: Optional[ReactionCollectionsStorage] = None


async def init(config: dict) -> None:
    global _instance
    _instance = ReactionCollectionsStorage(await init_pool(config))


async def storage() -> ReactionCollectionsStorage:
    if _instance is None:
        raise RuntimeError("reaction_collections storage not initialised")

    return _instance

