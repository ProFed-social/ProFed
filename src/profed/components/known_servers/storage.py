# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from typing import List, Optional
from profed.core.persistence.base_storage import BaseStorage, init_pool


class _Storage(BaseStorage):
    def __init__(self, pool):
        super().__init__(pool)

    async def ensure_schema(self) -> None:
        await self.execute("""CREATE UNLOGGED TABLE IF NOT EXISTS
                              known_servers.host (host TEXT NOT NULL,
                                                  PRIMARY KEY (host))""")
        await self.execute("""CREATE UNLOGGED TABLE IF NOT EXISTS
                              known_servers.inspection
                                    (host          TEXT        NOT NULL,
                                     checked_at    TIMESTAMPTZ NOT NULL,
                                     stable_since  TIMESTAMPTZ NOT NULL,
                                     last_modified TEXT,
                                     etag          TEXT,
                                     content_hash  TEXT,
                                     PRIMARY KEY (host))""")
        await self.execute("""CREATE UNLOGGED TABLE IF NOT EXISTS
                              known_servers.claim
                                    (host             TEXT        NOT NULL,
                                     cycle            INTEGER     NOT NULL,
                                     attempt          INTEGER     NOT NULL,
                                     state            TEXT        NOT NULL,
                                     first_attempt_at TIMESTAMPTZ,
                                     attempted_at     TIMESTAMPTZ,
                                     settled_at       TIMESTAMPTZ,
                                     next_due_at      TIMESTAMPTZ,
                                     PRIMARY KEY (host))""")
        await self.execute("""CREATE INDEX IF NOT EXISTS claim_due
                              ON known_servers.claim (next_due_at)""")

    async def remember_host(self, host: str) -> None:
        await self.execute("""INSERT INTO known_servers.host (host)
                              VALUES ($1)
                              ON CONFLICT (host) DO NOTHING""",
                           host)

    async def forget_host(self, host: str) -> None:
        await self.execute("""DELETE FROM known_servers.host WHERE host = $1""", host)

    async def record_check(self,
                           host: str,
                           checked_at,
                           stable_since,
                           last_modified: Optional[str],
                           etag: Optional[str],
                           content_hash: Optional[str]) -> None:
        await self.execute("""INSERT INTO known_servers.inspection
                                    (host, checked_at, stable_since, last_modified, etag, content_hash)
                              VALUES ($1, $2, $3, $4, $5, $6)
                              ON CONFLICT (host) DO UPDATE
                                  SET checked_at    = EXCLUDED.checked_at,
                                      stable_since  = EXCLUDED.stable_since,
                                      last_modified = EXCLUDED.last_modified,
                                      etag          = EXCLUDED.etag,
                                      content_hash  = EXCLUDED.content_hash""",
                           host,
                           checked_at,
                           stable_since,
                           last_modified,
                           etag,
                           content_hash)

    async def check_of(self, host: str) -> Optional[dict]:
        return await self.fetch_one("""SELECT host, checked_at, stable_since,
                                              last_modified, etag, content_hash
                                       FROM known_servers.inspection
                                       WHERE host = $1""",
                                    host)

    async def record_resolution(self, host: str, cycle: int, attempt: int, state: str, logged_at, next_due_at) -> None:
        await self.execute("""INSERT INTO known_servers.claim
                                    (host,
                                     cycle,
                                     attempt,
                                     state,
                                     first_attempt_at,
                                     attempted_at,
                                     settled_at,
                                     next_due_at)
                              VALUES
                                    ($1,
                                     $2,
                                     $3,
                                     $4,
                                     CASE WHEN $4 = 'attempting' THEN $5::timestamptz END,
                                     CASE WHEN $4 = 'attempting' THEN $5::timestamptz END,
                                     CASE WHEN $4 <> 'attempting' THEN $5::timestamptz END,
                                     $6::timestamptz)
                              ON CONFLICT (host) DO UPDATE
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
                                                         END""",
                           host,
                           cycle,
                           attempt,
                           state,
                           logged_at,
                           next_due_at)

    async def claim_of(self, host: str) -> Optional[dict]:
        return await self.fetch_one("""SELECT host, cycle, attempt, state,
                                              first_attempt_at, attempted_at, settled_at, next_due_at
                                       FROM known_servers.claim
                                       WHERE host = $1""",
                                    host)

    async def due(self, now, lease) -> List[dict]:
        return await self.fetch_all("""SELECT h.host
                                       FROM
                                            known_servers.host AS h LEFT JOIN
                                            known_servers.claim AS c ON c.host = h.host
                                       WHERE c.host IS NULL OR
                                             (c.state = 'attempting' AND
                                              c.attempted_at <= $1::timestamptz - $2::interval) OR
                                             (c.state <> 'attempting' AND
                                              COALESCE(c.next_due_at, $1::timestamptz) <= $1::timestamptz)""",
                                    now,
                                    lease)


_instance: Optional[_Storage] = None


async def init(config: dict) -> None:
    global _instance
    _instance = _Storage(await init_pool(config))


async def storage() -> _Storage:
    if _instance is None:
        raise RuntimeError("known_servers storage not initialised")
    return _instance

