# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from typing import Optional, Sequence

from profed.core.persistence.base_storage import BaseStorage, init_pool
from profed.core.readiness import NotReady


class _storage(BaseStorage):
    async def ensure_schema(self) -> None:
        await self.execute("""CREATE UNLOGGED TABLE IF NOT EXISTS api.user_timeline
                                  (username TEXT NOT NULL,
                                   object_url TEXT NOT NULL,
                                   addressed BOOLEAN NOT NULL,
                                   PRIMARY KEY (username, object_url))""")

    async def add(self, username: str, object_url: str, addressed: bool) -> None:
        await self.execute("""INSERT INTO
                                  api.user_timeline
                                      (username, object_url, addressed)
                              VALUES
                                  ($1, $2, $3)
                              ON CONFLICT (username, object_url) DO NOTHING""",
                           username,
                           object_url,
                           addressed)

    async def remove(self, username: str, object_url: str) -> None:
        await self.execute("""DELETE FROM
                                  api.user_timeline
                              WHERE
                                  username = $1 AND
                                  object_url = $2""",
                           username,
                           object_url)

    async def remove_object(self, object_url: str) -> None:
        await self.execute("""DELETE FROM
                                  api.user_timeline
                              WHERE
                                  object_url = $1""",
                           object_url)

    async def fetch(self,
                    username: str,
                    viewer: str,
                    limit: int = 20,
                    max_id: Optional[str] = None,
                    since_id: Optional[str] = None) -> list[dict]:
        return await self.fetch_all("""
            WITH
                private_access AS NOT MATERIALIZED
                    (SELECT
                         object_url
                     FROM
                         api.private_object_access
                     WHERE
                         actor_url = $5),
                follows AS NOT MATERIALIZED
                    (SELECT
                         following
                     FROM
                         api.follows
                     WHERE
                         follower = $5 AND
                         state = 'accepted'),
                target AS
                    (SELECT
                         t.*
                     FROM
                         api.as_objects AS t LEFT JOIN
                         private_access AS ta ON ta.object_url = t.url LEFT JOIN
                         follows AS tf ON tf.following = t.actor_url
                     WHERE
                         t.visibility = 'public' OR
                         t.actor_url = $5 OR
                         ta.object_url IS NOT NULL OR
                         (t.visibility = 'followers' AND tf.following IS NOT NULL))
            SELECT
                o.mastodon_id,
                o.url,
                o.actor_url,
                o.kind,
                o.status,
                r.content
            FROM
                api.as_objects AS o JOIN
                api.user_timeline AS ut ON ut.object_url = o.url JOIN
                target AS t ON t.url = COALESCE(o.target_url, o.url) CROSS JOIN LATERAL
                (SELECT api.resolve_content(o.url) AS content) AS r
            WHERE
                ut.username = $1 AND
                (ut.addressed OR
                 o.actor_url = $5 OR
                 EXISTS (SELECT
                             1
                         FROM
                             follows AS f
                         WHERE
                             f.following = o.actor_url)) AND
                ($3::numeric IS NULL OR o.mastodon_id < $3::numeric) AND
                ($4::numeric IS NULL OR o.mastodon_id > $4::numeric) AND
                r.content IS NOT NULL
            ORDER BY
                o.mastodon_id DESC
            LIMIT $2""",
                                    username,
                                    limit,
                                    max_id,
                                    since_id,
                                    viewer)

    def roots(self, username: str, viewer: str, max_depth: int = 20, hide: Sequence[str] = ()):
        return self.stream("""SELECT
                                  o.mastodon_id,
                                  api.discussion_root(api.content_url(o.url), $2) AS discussion
                              FROM
                                  api.as_objects AS o JOIN
                                  api.user_timeline AS ut ON ut.object_url = o.url
                              WHERE
                                  ut.username = $1 AND
                                  o.visibility::text <> ALL($3::text[]) AND
                                  (ut.addressed OR
                                   o.actor_url = $4 OR
                                   EXISTS (SELECT
                                               1
                                           FROM
                                               api.follows AS f
                                           WHERE
                                               f.follower = $4 AND
                                               f.following = o.actor_url AND
                                               f.state = 'accepted'))
                              ORDER BY
                                  o.mastodon_id DESC""",
                           username,
                           max_depth,
                           list(hide),
                           viewer)


_instance: _storage | None = None


async def init(config: dict[str, str]) -> None:
    global _instance
    _instance = _storage(await init_pool(config))


async def storage() -> _storage:
    if _instance is None:
        raise NotReady("user_timeline storage is not initialized.")
    return _instance

