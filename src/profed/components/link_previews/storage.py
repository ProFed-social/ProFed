# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from profed.core.persistence.base_storage import init_pool
from profed.core.readiness import NotReady
from profed.federation.claims import ClaimStorage


class LinkPreviewsStorage(ClaimStorage):
    def __init__(self, pool):
        super().__init__(pool, schema="link_previews", table="object_link", column="link_url")

    async def ensure_schema(self) -> None:
        await self.execute("""CREATE UNLOGGED TABLE IF NOT EXISTS link_previews.object_link
                                  (object_url TEXT NOT NULL,
                                   link_url TEXT NOT NULL,
                                   PRIMARY KEY (object_url, link_url))""")
        await self.execute("""CREATE INDEX IF NOT EXISTS object_link_by_link
                              ON link_previews.object_link (link_url)""")
        await self.execute("""CREATE UNLOGGED TABLE IF NOT EXISTS link_previews.preview
                                  (link_url TEXT NOT NULL,
                                   state TEXT NOT NULL,
                                   card JSONB,
                                   checked_at TIMESTAMPTZ NOT NULL,
                                   stable_since TIMESTAMPTZ NOT NULL,
                                   last_modified TEXT,
                                   etag TEXT,
                                   content_hash TEXT,
                                   PRIMARY KEY (link_url))""")
        await self.ensure_claims()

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

    async def record_preview(self,
                             link_url: str,
                             state: str,
                             card: dict | None,
                             checked_at,
                             stable_since,
                             last_modified: str | None,
                             etag: str | None,
                             content_hash: str | None) -> None:
        await self.execute("""INSERT INTO
                                  link_previews.preview
                                      (link_url, state, card, checked_at, stable_since, last_modified, etag,
                                       content_hash)
                              VALUES
                                  ($1, $2, $3, $4, $5, $6, $7, $8)
                              ON CONFLICT (link_url) DO UPDATE
                                  SET
                                      state = EXCLUDED.state,
                                      card = EXCLUDED.card,
                                      checked_at = EXCLUDED.checked_at,
                                      stable_since = EXCLUDED.stable_since,
                                      last_modified = EXCLUDED.last_modified,
                                      etag = EXCLUDED.etag,
                                      content_hash = EXCLUDED.content_hash""",
                           link_url,
                           state,
                           card,
                           checked_at,
                           stable_since,
                           last_modified,
                           etag,
                           content_hash)

    async def forget_preview(self, link_url: str) -> None:
        await self.execute("""DELETE FROM
                                  link_previews.preview
                              WHERE
                                  link_url = $1""",
                           link_url)

    async def preview_of(self, link_url: str) -> dict | None:
        return await self.fetch_one("""SELECT
                                           link_url,
                                           state,
                                           card,
                                           checked_at,
                                           stable_since,
                                           last_modified,
                                           etag,
                                           content_hash
                                       FROM
                                           link_previews.preview
                                       WHERE
                                           link_url = $1""",
                                    link_url)

    async def orphaned(self) -> list:
        return await self.fetch_all("""SELECT
                                           p.link_url
                                       FROM
                                           link_previews.preview AS p LEFT JOIN
                                           link_previews.object_link AS l ON l.link_url = p.link_url
                                       WHERE
                                           l.link_url IS NULL""")


_instance: LinkPreviewsStorage | None = None


async def init(config: dict) -> None:
    global _instance
    _instance = LinkPreviewsStorage(await init_pool(config))


async def storage() -> LinkPreviewsStorage:
    if _instance is None:
        raise NotReady("link_previews storage not initialized")

    return _instance

