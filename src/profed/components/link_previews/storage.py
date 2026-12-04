# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from profed.core.persistence.base_storage import BaseStorage, init_pool
from profed.core.readiness import NotReady


class _Storage(BaseStorage):
    def __init__(self, pool):
        super().__init__(pool)

    async def ensure_schema(self) -> None:
        await self.execute("""CREATE TABLE IF NOT EXISTS link_previews.object_link
                                  (object_url TEXT NOT NULL,
                                   link_url   TEXT NOT NULL,
                                   PRIMARY KEY (object_url, link_url))""")

    async def replace_links(self, object_url: str, link_urls: list) -> None:
        await self.execute("""DELETE FROM
                                  link_previews.object_link
                              WHERE
                                  object_url = $1 AND
                                  link_url <> ALL($2)""",
                           object_url,
                           link_urls)

        for link_url in link_urls:
            await self.execute("""INSERT INTO
                                      link_previews.object_link
                                          (object_url, link_url)
                                  VALUES
                                      ($1, $2)
                                  ON CONFLICT (object_url, link_url) DO NOTHING""",
                               object_url,
                               link_url)

    async def forget_object(self, object_url: str) -> None:
        await self.execute("""DELETE FROM
                                  link_previews.object_link
                              WHERE
                                  object_url = $1""",
                           object_url)

    async def links_of(self, object_url: str) -> list:
        return [row["link_url"]
                for row in await self.fetch_all("""SELECT
                                                       link_url
                                                   FROM
                                                       link_previews.object_link
                                                   WHERE
                                                       object_url = $1
                                                   ORDER BY
                                                       link_url""",
                                                object_url)]


_instance: _Storage | None = None


async def init(config: dict) -> None:
    global _instance
    _instance = _Storage(await init_pool(config))


async def storage() -> _Storage:
    if _instance is None:
        raise NotReady("link_previews storage not initialized")

    return _instance

