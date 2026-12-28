# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from typing import Optional
from profed.core.persistence.base_storage import init_pool
from profed.federation.claims import ClaimStorage


class KnownServersStorage(ClaimStorage):
    def __init__(self, pool):
        super().__init__(pool, schema="known_servers", table="host", column="host")

    async def ensure_schema(self) -> None:
        await self.execute("""CREATE UNLOGGED TABLE IF NOT EXISTS known_servers.host
                                  (host TEXT NOT NULL,
                                   PRIMARY KEY (host))""")
        await self.execute("""CREATE UNLOGGED TABLE IF NOT EXISTS known_servers.inspection
                                  (host TEXT NOT NULL,
                                   checked_at TIMESTAMPTZ NOT NULL,
                                   stable_since TIMESTAMPTZ NOT NULL,
                                   last_modified TEXT,
                                   etag TEXT,
                                   content_hash TEXT,
                                   PRIMARY KEY (host))""")
        await self.ensure_claims()

    async def remember_host(self, host: str) -> None:
        await self.execute("""INSERT INTO
                                  known_servers.host
                                      (host)
                              VALUES
                                  ($1)
                              ON CONFLICT (host) DO NOTHING""",
                           host)

    async def forget_host(self, host: str) -> None:
        await self.execute("""DELETE FROM
                                  known_servers.host
                              WHERE
                                  host = $1""",
                           host)

    async def record_check(self,
                           host: str,
                           checked_at,
                           stable_since,
                           last_modified: Optional[str],
                           etag: Optional[str],
                           content_hash: Optional[str]) -> None:
        await self.execute("""INSERT INTO
                                  known_servers.inspection
                                      (host, checked_at, stable_since, last_modified, etag, content_hash)
                              VALUES
                                  ($1, $2, $3, $4, $5, $6)
                              ON CONFLICT (host) DO UPDATE
                                  SET
                                      checked_at = EXCLUDED.checked_at,
                                      stable_since = EXCLUDED.stable_since,
                                      last_modified = EXCLUDED.last_modified,
                                      etag = EXCLUDED.etag,
                                      content_hash = EXCLUDED.content_hash""",
                           host,
                           checked_at,
                           stable_since,
                           last_modified,
                           etag,
                           content_hash)

    async def check_of(self, host: str) -> Optional[dict]:
        return await self.fetch_one("""SELECT
                                           host,
                                           checked_at,
                                           stable_since,
                                           last_modified,
                                           etag,
                                           content_hash
                                       FROM
                                           known_servers.inspection
                                       WHERE
                                           host = $1""",
                                    host)


_instance: Optional[KnownServersStorage] = None


async def init(config: dict) -> None:
    global _instance
    _instance = KnownServersStorage(await init_pool(config))


async def storage() -> KnownServersStorage:
    if _instance is None:
        raise RuntimeError("known_servers storage not initialised")

    return _instance

