# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime
from typing import Optional
from profed.core.persistence.base_storage import BaseStorage, init_pool
from profed.core.readiness import NotReady


class _Storage(BaseStorage):
    def __init__(self, pool):
        super().__init__(pool)

    async def ensure_schema(self) -> None:
        await self.execute("""CREATE UNLOGGED TABLE IF NOT EXISTS api.s2s_inbox_public_keys
                                  (actor_url TEXT PRIMARY KEY,
                                   key_address TEXT NOT NULL,
                                   acct TEXT,
                                   public_key_pem TEXT NOT NULL,
                                   fetched_at TIMESTAMPTZ NOT NULL)""")
        await self.execute("""CREATE INDEX IF NOT EXISTS s2s_inbox_public_keys_key_address ON
                                  api.s2s_inbox_public_keys (key_address)""")

    async def upsert(self,
                     actor_url: str,
                     key_address: str,
                     acct: Optional[str],
                     public_key_pem: str,
                     fetched_at: datetime) -> None:
        await self.execute("""INSERT INTO
                                  api.s2s_inbox_public_keys
                                      (actor_url, key_address, acct, public_key_pem, fetched_at)
                              VALUES
                                  ($1, $2, $3, $4, $5)
                              ON CONFLICT (actor_url) DO UPDATE
                                  SET key_address = EXCLUDED.key_address,
                                      acct = EXCLUDED.acct,
                                      public_key_pem = EXCLUDED.public_key_pem,
                                      fetched_at = EXCLUDED.fetched_at""",
                           actor_url,
                           key_address,
                           acct,
                           public_key_pem,
                           fetched_at)

    async def signer(self, address: str) -> Optional[dict]:
        return await self.fetch_one("""SELECT
                                           actor_url,
                                           acct,
                                           public_key_pem,
                                           fetched_at
                                       FROM
                                           api.s2s_inbox_public_keys
                                       WHERE
                                           $1 IN (actor_url, key_address)
                                       ORDER BY
                                           actor_url = $1 DESC,
                                           actor_url
                                       LIMIT
                                           1""",
                                    address)


_instance: _Storage | None = None


async def init(config: dict) -> None:
    global _instance
    _instance = _Storage(await init_pool(config))


async def storage() -> _Storage:
    if _instance is None:
        raise NotReady("s2s inbox public keys storage not initialized")
    return _instance

