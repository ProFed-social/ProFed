# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from profed.core.persistence.base_storage import BaseStorage, init_pool
from profed.core.readiness import NotReady


class _Storage(BaseStorage):
    def __init__(self, pool):
        super().__init__(pool)

    async def ensure_schema(self) -> None:
        await self.execute("""CREATE UNLOGGED TABLE IF NOT EXISTS api.link_previews
                                  (link_url TEXT  NOT NULL,
                                   card     JSONB NOT NULL,
                                   PRIMARY KEY (link_url))""")

    async def upsert(self, link_url: str, card: dict) -> None:
        await self.execute("""INSERT INTO api.link_previews
                              (link_url, card)
                              VALUES
                                  ($1, $2)
                              ON CONFLICT (link_url) DO UPDATE
                                  SET card = EXCLUDED.card""",
                           link_url,
                           card)

    async def delete(self, link_url: str) -> None:
        await self.execute("""DELETE FROM
                                  api.link_previews
                              WHERE
                                  link_url = $1""",
                           link_url)


_instance: _Storage | None = None


async def init(config: dict) -> None:
    global _instance
    _instance = _Storage(await init_pool(config))


async def storage() -> _Storage:
    if _instance is None:
        raise NotReady("api link_previews storage not initialized")

    return _instance

