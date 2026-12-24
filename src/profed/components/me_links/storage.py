# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from typing import List, Optional
from profed.core.persistence.base_storage import BaseStorage, init_pool


class MeLinksStorage(BaseStorage):
    async def ensure_schema(self) -> None:
        await self.execute("""CREATE UNLOGGED TABLE IF NOT EXISTS
                              me_links.link
                                    (actor_url   TEXT NOT NULL,
                                     profile_url TEXT NOT NULL,
                                     link_url    TEXT NOT NULL,
                                     PRIMARY KEY (actor_url, link_url))""")
        await self.execute("""CREATE UNLOGGED TABLE IF NOT EXISTS
                              me_links.profile
                                    (profile_url TEXT PRIMARY KEY,
                                     actor_url   TEXT NOT NULL)""")
        await self.execute("""CREATE UNLOGGED TABLE IF NOT EXISTS
                              me_links.verification
                                    (actor_url        TEXT        NOT NULL,
                                     link_url         TEXT        NOT NULL,
                                     state            TEXT        NOT NULL,
                                     checked_at       TIMESTAMPTZ NOT NULL,
                                     stable_since     TIMESTAMPTZ NOT NULL,
                                     last_modified    TEXT,
                                     etag             TEXT,
                                     content_hash     TEXT,
                                     PRIMARY KEY (actor_url, link_url))""")
        await self.execute("""CREATE UNLOGGED TABLE IF NOT EXISTS
                              me_links.claim
                                    (actor_url        TEXT        NOT NULL,
                                     link_url         TEXT        NOT NULL,
                                     cycle            INTEGER     NOT NULL,
                                     attempt          INTEGER     NOT NULL,
                                     state            TEXT        NOT NULL,
                                     first_attempt_at TIMESTAMPTZ,
                                     attempted_at     TIMESTAMPTZ,
                                     settled_at       TIMESTAMPTZ,
                                     next_due_at      TIMESTAMPTZ,
                                     PRIMARY KEY (actor_url, link_url))""")
        await self.execute("""CREATE INDEX IF NOT EXISTS claim_due
                              ON me_links.claim (next_due_at)""")

    async def replace_links(self, actor_url: str, profile_url: str, link_urls: List[str]) -> None:
        await self.execute("""DELETE FROM me_links.link
                              WHERE actor_url = $1 AND link_url <> ALL($2)""",
                           actor_url,
                           link_urls)
        for link_url in link_urls:
            await self.execute("""INSERT INTO me_links.link (actor_url, profile_url, link_url)
                                  VALUES ($1, $2, $3)
                                  ON CONFLICT (actor_url, link_url) DO UPDATE
                                      SET profile_url = EXCLUDED.profile_url""",
                               actor_url,
                               profile_url,
                               link_url)

    async def forget_links(self, actor_url: str) -> None:
        await self.execute("""DELETE FROM me_links.link
                              WHERE actor_url = $1""",
                           actor_url)

    async def remember_profile(self, actor_url: str, profile_url: str) -> None:
        await self.execute("""INSERT INTO
                                  me_links.profile
                                      (profile_url, actor_url)
                              VALUES
                                  ($1, $2)
                              ON CONFLICT (profile_url) DO UPDATE
                                  SET actor_url = EXCLUDED.actor_url""",
                           profile_url,
                           actor_url)

    async def forget_profiles(self, actor_url: str) -> None:
        await self.execute("""DELETE FROM
                                  me_links.profile
                              WHERE
                                  actor_url = $1""",
                           actor_url)

    async def profiles_of(self, actor_url: str) -> List[str]:
        return [row["profile_url"]
                for row in await self.fetch_all("""SELECT
                                                       profile_url
                                                   FROM
                                                       me_links.profile
                                                   WHERE
                                                       actor_url = $1""",
                                                actor_url)]

    async def links_of(self, actor_url: str) -> List[str]:
        rows = await self.fetch_all("""SELECT link_url
                                       FROM me_links.link
                                       WHERE actor_url = $1""",
                                    actor_url)
        return [row["link_url"] for row in rows]

    async def links_from_profile(self, profile_url: str) -> List[str]:
        return [row["link_url"]
                for row in await self.fetch_all("""SELECT
                                                       link_url
                                                   FROM
                                                       me_links.link
                                                   WHERE
                                                       profile_url = $1 OR
                                                       actor_url IN (SELECT
                                                                         actor_url
                                                                     FROM
                                                                         me_links.profile
                                                                     WHERE
                                                                         profile_url = $1)""",
                                                profile_url)]

    async def record_verification(self,
                                  actor_url: str,
                                  link_url: str,
                                  state: str,
                                  checked_at,
                                  stable_since,
                                  last_modified: Optional[str],
                                  etag: Optional[str],
                                  content_hash: Optional[str]) -> None:
        await self.execute("""INSERT INTO me_links.verification
                                    (actor_url,
                                     link_url,
                                     state,
                                     checked_at,
                                     stable_since,
                                     last_modified,
                                     etag,
                                     content_hash)
                              VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
                              ON CONFLICT (actor_url, link_url) DO UPDATE
                                  SET state = EXCLUDED.state,
                                      checked_at = EXCLUDED.checked_at,
                                      stable_since = EXCLUDED.stable_since,
                                      last_modified = EXCLUDED.last_modified,
                                      etag = EXCLUDED.etag,
                                      content_hash = EXCLUDED.content_hash""",
                           actor_url,
                           link_url,
                           state,
                           checked_at,
                           stable_since,
                           last_modified,
                           etag,
                           content_hash)

    async def forget_verification(self, actor_url: str, link_url: str) -> None:
        await self.execute("""DELETE FROM me_links.verification
                              WHERE actor_url = $1 AND link_url = $2""",
                           actor_url,
                           link_url)

    async def verification(self, actor_url: str, link_url: str) -> Optional[dict]:
        return await self.fetch_one("""SELECT
                                            actor_url,
                                            link_url,
                                            state,
                                            checked_at,
                                            stable_since,
                                            last_modified, etag,
                                            content_hash
                                       FROM me_links.verification
                                       WHERE actor_url = $1 AND link_url = $2""",
                                    actor_url,
                                    link_url)

    async def record_resolution(self,
                                actor_url: str,
                                link_url: str,
                                cycle: int,
                                attempt: int,
                                state: str,
                                logged_at,
                                next_due_at) -> None:
        await self.execute("""INSERT INTO me_links.claim
                                    (actor_url,
                                     link_url,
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
                                     $5,
                                     CASE WHEN $5 = 'attempting' THEN $6::timestamptz END,
                                     CASE WHEN $5 = 'attempting' THEN $6::timestamptz END,
                                     CASE WHEN $5 <> 'attempting' THEN $6::timestamptz END,
                                     $7::timestamptz)
                              ON CONFLICT (actor_url, link_url) DO UPDATE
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
                           actor_url,
                           link_url,
                           cycle,
                           attempt,
                           state,
                           logged_at,
                           next_due_at)

    async def claim_of(self, actor_url: str, link_url: str) -> Optional[dict]:
        return await self.fetch_one("""SELECT
                                           actor_url,
                                           link_url,
                                           cycle,
                                           attempt,
                                           state,
                                           first_attempt_at,
                                           attempted_at,
                                           settled_at,
                                           next_due_at
                                       FROM me_links.claim
                                       WHERE actor_url = $1 AND link_url = $2""",
                                    actor_url,
                                    link_url)

    async def orphaned(self) -> List[dict]:
        return await self.fetch_all("""SELECT
                                            v.actor_url, v.link_url
                                       FROM
                                            me_links.verification AS v LEFT JOIN
                                            me_links.link AS l ON l.actor_url = v.actor_url AND
                                                                  l.link_url = v.link_url
                                       WHERE l.link_url IS NULL""")

    async def due(self, now, lease) -> List[dict]:
        return await self.fetch_all("""SELECT
                                            l.actor_url, l.profile_url, l.link_url
                                       FROM
                                            me_links.link AS l LEFT JOIN
                                            me_links.claim AS c ON c.actor_url = l.actor_url AND
                                                                   c.link_url = l.link_url
                                       WHERE c.link_url IS NULL OR
                                             (c.state = 'attempting' AND
                                              c.attempted_at <= $1::timestamptz - $2::interval) OR
                                             (c.state <> 'attempting' AND
                                              COALESCE(c.next_due_at, $1::timestamptz) <= $1::timestamptz)""",
                                    now,
                                    lease)


_instance: Optional[MeLinksStorage] = None


async def init(config: dict) -> None:
    global _instance
    _instance = MeLinksStorage(await init_pool(config))


async def storage() -> MeLinksStorage:
    if _instance is None:
        raise RuntimeError("me_links storage not initialised")
    return _instance

