# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime
from typing import NoReturn, Optional

from profed.core.persistence.base_storage import BaseStorage, init_pool


class MoveStorage(BaseStorage):
    async def ensure_schema(self) -> None:
        await self.execute("""CREATE UNLOGGED TABLE IF NOT EXISTS move_handler.follows
                                  (follower TEXT NOT NULL,
                                   following TEXT NOT NULL,
                                   accepted_at TIMESTAMPTZ,
                                   follow_activity_id TEXT,
                                   PRIMARY KEY (follower, following))""")
        await self.execute("""CREATE UNLOGGED TABLE IF NOT EXISTS move_handler.actors
                                  (actor_url TEXT PRIMARY KEY,
                                   moved_to TEXT,
                                   also_known_as TEXT[] NOT NULL)""")
        await self.execute("""CREATE UNLOGGED TABLE IF NOT EXISTS move_handler.moves
                                  (activity_id TEXT NOT NULL,
                                   follower TEXT NOT NULL,
                                   source TEXT NOT NULL,
                                   target TEXT NOT NULL,
                                   received_at TIMESTAMPTZ NOT NULL,
                                   PRIMARY KEY (activity_id, follower))""")
        await self.execute("""CREATE INDEX IF NOT EXISTS moves_source ON move_handler.moves (source)""")
        await self.execute("""CREATE INDEX IF NOT EXISTS moves_target ON move_handler.moves (target)""")

    async def followed(self,
                       follower: str,
                       following: str,
                       accepted_at: Optional[datetime],
                       follow_activity_id: Optional[str]) -> None:
        await self.execute("""INSERT INTO
                                  move_handler.follows
                                      (follower, following, accepted_at, follow_activity_id)
                              VALUES
                                  ($1, $2, $3, $4)
                              ON CONFLICT (follower, following) DO UPDATE
                                  SET accepted_at = COALESCE(follows.accepted_at, EXCLUDED.accepted_at),
                                      follow_activity_id = COALESCE(EXCLUDED.follow_activity_id,
                                                                    follows.follow_activity_id)""",
                           follower,
                           following,
                           accepted_at,
                           follow_activity_id)

    async def unfollowed(self, follower: str, following: str) -> None:
        await self.execute("""DELETE FROM
                                  move_handler.follows
                              WHERE
                                  follower = $1 AND
                                  following = $2""",
                           follower,
                           following)

    async def described(self, actor_url: str, moved_to: Optional[str], also_known_as: list[str]) -> None:
        await self.execute("""INSERT INTO
                                  move_handler.actors
                                      (actor_url, moved_to, also_known_as)
                              VALUES
                                  ($1, $2, $3)
                              ON CONFLICT (actor_url) DO UPDATE
                                  SET moved_to = EXCLUDED.moved_to,
                                      also_known_as = EXCLUDED.also_known_as""",
                           actor_url,
                           moved_to,
                           also_known_as)

    async def announced(self, activity_id: str, follower: str, source: str, target: str, received_at: datetime) -> None:
        await self.execute("""INSERT INTO
                                  move_handler.moves
                                      (activity_id, follower, source, target, received_at)
                              VALUES
                                  ($1, $2, $3, $4, $5)
                              ON CONFLICT (activity_id, follower) DO NOTHING""",
                           activity_id,
                           follower,
                           source,
                           target,
                           received_at)

    async def confirmed(self, actor_url: str) -> list[dict]:
        return await self.fetch_all("""SELECT
                                           move.activity_id,
                                           move.follower,
                                           move.source,
                                           move.target,
                                           former.follow_activity_id,
                                           EXISTS (SELECT
                                                       1
                                                   FROM
                                                       move_handler.follows AS present
                                                   WHERE
                                                       present.follower = move.follower AND
                                                       present.following = move.target) AS follows_target
                                       FROM
                                           move_handler.moves AS move
                                           JOIN move_handler.actors AS new ON
                                               new.actor_url = move.target AND
                                               move.source = ANY(new.also_known_as)
                                           JOIN move_handler.follows AS former ON
                                               former.follower = move.follower AND
                                               former.following = move.source AND
                                               former.accepted_at <= move.received_at
                                           LEFT JOIN move_handler.actors AS old ON
                                               old.actor_url = move.source
                                       WHERE
                                           $1 IN (move.source, move.target) AND
                                           COALESCE(old.moved_to, move.target) = move.target
                                       ORDER BY
                                           move.received_at,
                                           move.follower""",
                                    actor_url)


def held() -> tuple:
    instance: dict = {}

    def missing() -> NoReturn:
        raise RuntimeError("move_handler storage not initialised")

    async def init(config: dict) -> None:
        instance["storage"] = MoveStorage(await init_pool(config))

    async def storage() -> MoveStorage:
        return instance["storage"] if "storage" in instance else missing()

    return init, storage


init, storage = held()

