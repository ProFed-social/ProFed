# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime, timedelta
from typing import Optional
from profed.core.persistence.base_storage import BaseStorage, init_pool


class _Storage(BaseStorage):
    def __init__(self, pool):
        super().__init__(pool)

    async def ensure_schema(self) -> None:
        await self.execute("""CREATE SCHEMA IF NOT EXISTS reaction_collections""")
        await self.execute("""CREATE UNLOGGED TABLE IF NOT EXISTS
                              reaction_collections.collection
                                    (object_url     TEXT NOT NULL,
                                     collection_url TEXT NOT NULL,
                                     PRIMARY KEY (object_url))""")
        await self.execute("""CREATE UNLOGGED TABLE IF NOT EXISTS
                              reaction_collections.claim
                                    (object_url       TEXT        NOT NULL,
                                     cycle            INTEGER     NOT NULL,
                                     attempt          INTEGER     NOT NULL,
                                     state            TEXT        NOT NULL,
                                     first_attempt_at TIMESTAMPTZ,
                                     attempted_at     TIMESTAMPTZ,
                                     settled_at       TIMESTAMPTZ,
                                     next_due_at      TIMESTAMPTZ,
                                     stable_since     TIMESTAMPTZ,
                                     content_hash     TEXT,
                                     PRIMARY KEY (object_url))""")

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

    async def collection_of(self, object_url: str) -> Optional[dict]:
        return await self.fetch_one("""SELECT
                                           object_url,
                                           collection_url
                                       FROM
                                           reaction_collections.collection
                                       WHERE
                                           object_url = $1""",
                                    object_url)

    async def claim_of(self, object_url: str) -> Optional[dict]:
        return await self.fetch_one("""SELECT
                                           object_url,
                                           cycle,
                                           attempt,
                                           state,
                                           first_attempt_at,
                                           attempted_at,
                                           settled_at,
                                           next_due_at,
                                           stable_since,
                                           content_hash
                                       FROM
                                           reaction_collections.claim
                                       WHERE
                                           object_url = $1""",
                                    object_url)

    async def due(self, now: datetime, lease: timedelta) -> list:
        return await self.fetch_all("""SELECT
                                           c.object_url
                                       FROM
                                           reaction_collections.collection AS c LEFT JOIN
                                           reaction_collections.claim AS k ON k.object_url = c.object_url
                                       WHERE
                                           k.object_url IS NULL OR
                                           (k.state = 'attempting' AND
                                            k.attempted_at <= $1::timestamptz - $2::interval) OR
                                           (k.state NOT IN ('attempting', 'tombstone') AND
                                            COALESCE(k.next_due_at, $1::timestamptz) <= $1::timestamptz)""",
                                    now,
                                    lease)

    async def record_resolution(self,
                                object_url: str,
                                cycle: int,
                                attempt: int,
                                state: str,
                                emitted_at: datetime,
                                next_due_at: Optional[datetime],
                                stable_since: Optional[datetime],
                                content_hash: Optional[str]) -> None:
        await self.execute("""INSERT INTO
                                  reaction_collections.claim
                                      (object_url,
                                       cycle,
                                       attempt,
                                       state,
                                       first_attempt_at,
                                       attempted_at,
                                       settled_at,
                                       next_due_at,
                                       stable_since,
                                       content_hash)
                              VALUES
                                  ($1,
                                   $2,
                                   $3,
                                   $4,
                                   CASE WHEN $4 = 'attempting' THEN $5::timestamptz END,
                                   CASE WHEN $4 = 'attempting' THEN $5::timestamptz END,
                                   CASE WHEN $4 <> 'attempting' THEN $5::timestamptz END,
                                   $6::timestamptz,
                                   $7::timestamptz,
                                   $8)
                              ON CONFLICT (object_url) DO UPDATE
                                  SET cycle            = EXCLUDED.cycle,
                                      attempt          = EXCLUDED.attempt,
                                      state            = EXCLUDED.state,
                                      first_attempt_at = CASE
                                                             WHEN claim.cycle = EXCLUDED.cycle THEN
                                                                 COALESCE(claim.first_attempt_at,
                                                                          EXCLUDED.first_attempt_at)
                                                             ELSE EXCLUDED.first_attempt_at
                                                         END,
                                      attempted_at     = CASE
                                                             WHEN claim.cycle = EXCLUDED.cycle THEN
                                                                 COALESCE(EXCLUDED.attempted_at, claim.attempted_at)
                                                             ELSE EXCLUDED.attempted_at
                                                         END,
                                      settled_at       = CASE
                                                             WHEN claim.cycle = EXCLUDED.cycle THEN
                                                                 COALESCE(EXCLUDED.settled_at, claim.settled_at)
                                                             ELSE EXCLUDED.settled_at
                                                         END,
                                      next_due_at      = CASE
                                                             WHEN claim.cycle = EXCLUDED.cycle THEN
                                                                 COALESCE(EXCLUDED.next_due_at, claim.next_due_at)
                                                             ELSE EXCLUDED.next_due_at
                                                         END,
                                      stable_since     = COALESCE(EXCLUDED.stable_since, claim.stable_since),
                                      content_hash     = COALESCE(EXCLUDED.content_hash, claim.content_hash)""",
                           object_url,
                           cycle,
                           attempt,
                           state,
                           emitted_at,
                           next_due_at,
                           stable_since,
                           content_hash)


_instance: Optional[_Storage] = None


async def init(config: dict) -> None:
    global _instance
    _instance = _Storage(await init_pool(config))


async def storage() -> _Storage:
    if _instance is None:
        raise RuntimeError("reaction_collections storage not initialised")
    return _instance

