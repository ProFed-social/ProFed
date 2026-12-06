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
        await self.execute("""CREATE INDEX IF NOT EXISTS object_link_by_link
                              ON link_previews.object_link (link_url)""")
        await self.execute("""CREATE TABLE IF NOT EXISTS link_previews.preview
                                  (link_url      TEXT        NOT NULL,
                                   state         TEXT        NOT NULL,
                                   cycle         INTEGER     NOT NULL,
                                   card          JSONB,
                                   checked_at    TIMESTAMPTZ NOT NULL,
                                   stable_since  TIMESTAMPTZ NOT NULL,
                                   next_due_at   TIMESTAMPTZ NOT NULL,
                                   failures      INTEGER     NOT NULL,
                                   last_modified TEXT,
                                   etag          TEXT,
                                   content_hash  TEXT,
                                   PRIMARY KEY (link_url))""")
        await self.execute("""CREATE INDEX IF NOT EXISTS preview_due
                              ON link_previews.preview (next_due_at)""")
        await self.execute("""CREATE TABLE IF NOT EXISTS link_previews.claim
                                  (link_url   TEXT        NOT NULL,
                                   cycle      INTEGER     NOT NULL,
                                   attempt    INTEGER     NOT NULL,
                                   claimed_at TIMESTAMPTZ NOT NULL,
                                   PRIMARY KEY (link_url))""")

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
                             cycle: int,
                             card: dict | None,
                             checked_at,
                             stable_since,
                             next_due_at,
                             last_modified: str | None,
                             etag: str | None,
                             content_hash: str | None) -> None:
        await self.execute("""INSERT INTO
                                  link_previews.preview
                                      (link_url,
                                       state,
                                       cycle,
                                       card,
                                       checked_at,
                                       stable_since,
                                       next_due_at,
                                       failures,
                                       last_modified,
                                       etag,
                                       content_hash)
                              VALUES
                                  ($1, $2, $3, $4, $5, $6, $7, 0, $8, $9, $10)
                              ON CONFLICT (link_url) DO UPDATE
                                  SET state         = EXCLUDED.state,
                                      cycle         = EXCLUDED.cycle,
                                      card          = EXCLUDED.card,
                                      checked_at    = EXCLUDED.checked_at,
                                      stable_since  = EXCLUDED.stable_since,
                                      next_due_at   = EXCLUDED.next_due_at,
                                      failures      = 0,
                                      last_modified = EXCLUDED.last_modified,
                                      etag          = EXCLUDED.etag,
                                      content_hash  = EXCLUDED.content_hash""",
                           link_url,
                           state,
                           cycle,
                           card,
                           checked_at,
                           stable_since,
                           next_due_at,
                           last_modified,
                           etag,
                           content_hash)

    async def record_failure(self,
                             link_url: str,
                             state: str,
                             cycle: int,
                             checked_at,
                             next_due_at,
                             failures: int) -> None:
        await self.execute("""INSERT INTO
                                  link_previews.preview
                                      (link_url, state, cycle, card, checked_at, stable_since, next_due_at, failures)
                              VALUES
                                  ($1, $2, $3, NULL, $4, $4, $5, $6)
                              ON CONFLICT (link_url) DO UPDATE
                                  SET cycle       = EXCLUDED.cycle,
                                      checked_at  = EXCLUDED.checked_at,
                                      next_due_at = EXCLUDED.next_due_at,
                                      failures    = EXCLUDED.failures""",
                           link_url,
                           state,
                           cycle,
                           checked_at,
                           next_due_at,
                           failures)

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
                                           cycle,
                                           card,
                                           checked_at,
                                           stable_since,
                                           next_due_at,
                                           failures,
                                           last_modified,
                                           etag,
                                           content_hash
                                       FROM
                                           link_previews.preview
                                       WHERE
                                           link_url = $1""",
                                    link_url)

    async def record_claim(self, link_url: str, cycle: int, attempt: int, claimed_at) -> None:
        await self.execute("""INSERT INTO
                                  link_previews.claim
                                      (link_url, cycle, attempt, claimed_at)
                              VALUES
                                  ($1, $2, $3, $4)
                              ON CONFLICT (link_url) DO UPDATE
                                  SET cycle      = EXCLUDED.cycle,
                                      attempt    = EXCLUDED.attempt,
                                      claimed_at = EXCLUDED.claimed_at""",
                           link_url,
                           cycle,
                           attempt,
                           claimed_at)

    async def claim_of(self, link_url: str) -> dict | None:
        return await self.fetch_one("""SELECT
                                           link_url,
                                           cycle,
                                           attempt,
                                           claimed_at
                                       FROM
                                           link_previews.claim
                                       WHERE
                                           link_url = $1""",
                                    link_url)

    async def unchecked(self) -> list:
        return await self.fetch_all("""SELECT DISTINCT
                                           l.link_url
                                       FROM
                                           link_previews.object_link AS l
                                           LEFT JOIN link_previews.preview AS p ON p.link_url = l.link_url
                                       WHERE
                                           p.link_url IS NULL""")

    async def due(self, now) -> list:
        return await self.fetch_all("""SELECT
                                           p.link_url,
                                           p.cycle,
                                           EXISTS (SELECT
                                                       1
                                                   FROM
                                                       link_previews.object_link AS l
                                                   WHERE
                                                       l.link_url = p.link_url) AS still_linked
                                       FROM
                                           link_previews.preview AS p
                                       WHERE
                                           p.next_due_at <= $1""",
                                    now)


_instance: _Storage | None = None


async def init(config: dict) -> None:
    global _instance
    _instance = _Storage(await init_pool(config))


async def storage() -> _Storage:
    if _instance is None:
        raise NotReady("link_previews storage not initialized")

    return _instance

