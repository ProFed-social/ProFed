# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import json
from profed.core.persistence.base_storage import BaseStorage, init_pool
from profed.core.readiness import NotReady


class _Storage(BaseStorage):
    def __init__(self, pool):
        super().__init__(pool)

    async def ensure_schema(self) -> None:
        await self.execute("""CREATE UNLOGGED TABLE IF NOT EXISTS
                              delivery_splitter.follower_history
                                    (following TEXT      NOT NULL,
                                     follower  TEXT      NOT NULL,
                                     valid     TSTZRANGE NOT NULL,
                                     PRIMARY KEY (following, follower))""")
        await self.execute("""CREATE INDEX IF NOT EXISTS follower_history_follower
                              ON delivery_splitter.follower_history (follower)""")
        await self.execute("""CREATE UNLOGGED TABLE IF NOT EXISTS
                              delivery_splitter.object_recipients
                                    (object_url TEXT  PRIMARY KEY,
                                     recipients JSONB NOT NULL)""")

    async def get_recipients(self, object_url: str) -> set[str]:
        row = await self.fetch_one("""SELECT recipients
                                      FROM delivery_splitter.object_recipients
                                      WHERE object_url = $1""",
                                   object_url)
        return set(json.loads(row["recipients"])) if row else set()

    async def put_recipients(self, object_url: str, recipients: set[str]) -> None:
        await self.execute("""INSERT INTO delivery_splitter.object_recipients
                                    (object_url, recipients)
                              VALUES ($1, $2)
                              ON CONFLICT (object_url) DO UPDATE
                                  SET recipients = $2""",
                           object_url,
                           json.dumps(sorted(recipients)))

    async def drop_recipients(self, object_url: str) -> None:
        await self.execute("""DELETE FROM delivery_splitter.object_recipients
                              WHERE object_url = $1""",
                           object_url)

    async def accept_edge(self, following: str, follower: str, at) -> None:
        await self.execute("""INSERT INTO delivery_splitter.follower_history
                                    (following, follower, valid)
                              VALUES ($1, $2, tstzrange($3, 'infinity'::timestamptz))
                              ON CONFLICT (following, follower) DO UPDATE
                                  SET valid = tstzrange($3, 'infinity'::timestamptz)""",
                           following,
                           follower,
                           at)

    async def delete_edge(self, following: str, follower: str, at) -> None:
        await self.execute("""UPDATE delivery_splitter.follower_history
                              SET valid = tstzrange(lower(valid), $3)
                              WHERE following = $1 AND follower = $2""",
                           following,
                           follower,
                           at)

    async def recipients_at(self, following: str, at) -> set[str]:
        rows = await self.fetch_all("""SELECT follower
                                       FROM delivery_splitter.follower_history
                                       WHERE following = $1
                                         AND valid @> $2::timestamptz""",
                                    following,
                                    at)
        return {row["follower"] for row in rows}

    async def followed_at(self, follower: str, at) -> set[str]:
        return {row["following"]
                for row in await self.fetch_all("""SELECT
                                                       following
                                                   FROM
                                                       delivery_splitter.follower_history
                                                   WHERE
                                                       follower = $1 AND
                                                       valid @> $2::timestamptz""",
                                                follower,
                                                at)}


_instance: _Storage | None = None


async def init(config: dict) -> None:
    global _instance
    _instance = _Storage(await init_pool(config))


async def storage() -> _Storage:
    if _instance is None:
        raise NotReady("delivery_splitter storage not initialized")
    return _instance

