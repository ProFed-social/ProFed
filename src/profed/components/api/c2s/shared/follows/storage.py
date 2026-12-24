# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from profed.core.persistence.base_storage import BaseStorage, init_pool


_EDGE = """FROM api.follows AS f
           JOIN api.known_accounts AS follower ON follower.actor_url = f.follower
           JOIN api.known_accounts AS following ON following.actor_url = f.following"""


class _Storage(BaseStorage):
    def __init__(self, pool):
        super().__init__(pool)

    async def ensure_schema(self) -> None:
        await self.execute("""CREATE UNLOGGED TABLE IF NOT EXISTS
                              api.follows (follower TEXT NOT NULL,
                                           following TEXT NOT NULL,
                                           state TEXT NOT NULL,
                                           follow_activity_id TEXT,
                                           PRIMARY KEY (follower, following))""")

    async def upsert(self, follower: str, following: str, state: str, follow_activity_id: str | None = None) -> None:
        await self.execute("""INSERT INTO api.follows (follower,
                                                       following,
                                                       state,
                                                       follow_activity_id)
                              VALUES ($1, $2, $3, $4)
                              ON CONFLICT (follower, following) DO UPDATE
                                  SET state = EXCLUDED.state,
                                      follow_activity_id = COALESCE(EXCLUDED.follow_activity_id,
                                                                    api.follows.follow_activity_id)""",
                           follower,
                           following,
                           state,
                           follow_activity_id)

    async def delete(self, follower: str, following: str) -> None:
        await self.execute("""DELETE FROM api.follows
                              WHERE follower = $1 AND following = $2""",
                           follower,
                           following)

    async def get_followers(self, following: str) -> list[str]:
        return [row["follower"]
                for row in await self.fetch_all(f"""SELECT
                                                        f.follower
                                                    {_EDGE}
                                                    WHERE
                                                        f.following = $1 AND
                                                        f.state = 'accepted'""",
                                                following)]

    async def get_following(self, follower: str) -> list[str]:
        return [row["following"]
                for row in await self.fetch_all(f"""SELECT
                                                        f.following
                                                    {_EDGE}
                                                    WHERE
                                                        f.follower = $1 AND
                                                        f.state = 'accepted'""",
                                                follower)]

    async def count_followers(self, following: str) -> int:
        return (await self.fetch_one(f"""SELECT
                                             COUNT(*) AS n
                                         {_EDGE}
                                         WHERE
                                             f.following = $1 AND
                                             f.state = 'accepted'""",
                                     following) or {"n": 0})["n"]

    async def count_following(self, follower: str) -> int:
        return (await self.fetch_one(f"""SELECT
                                             COUNT(*) AS n
                                         {_EDGE}
                                         WHERE
                                             f.follower = $1 AND
                                             f.state = 'accepted'""",
                                     follower) or {"n": 0})["n"]

    async def follow_requests(self, following: str) -> list[dict]:
        return await self.fetch_all(f"""SELECT
                                            follower.acct AS follower,
                                            follower.account_id AS follower_id,
                                            f.follow_activity_id
                                        {_EDGE}
                                        WHERE
                                            f.following = $1 AND
                                            f.state = 'requested'""",
                                    following)

    async def get(self, follower: str, following: str) -> dict | None:
        return await self.fetch_one("""SELECT
                                           follower,
                                           following,
                                           state,
                                           follow_activity_id
                                       FROM
                                           api.follows
                                       WHERE
                                           follower = $1 AND
                                           following = $2""",
                                    follower,
                                    following)

    async def relationships(self, viewer: str, ids: list[int]) -> dict[int, dict]:
        def between(rows: list[dict], target: int) -> dict:
            def states(own: str, other: str) -> set[str]:
                return {row["state"] for row in rows if row[own] == viewer and row[f"{other}_id"] == target}

            return {"following": "accepted" in states("follower", "following"),
                    "requested": "requested" in states("follower", "following"),
                    "followed_by": "accepted" in states("following", "follower")}

        def related(rows: list[dict]) -> dict[int, dict]:
            return {target: between(rows, target) for target in ids}

        return related(await self.fetch_all(f"""SELECT
                                                    f.follower,
                                                    follower.account_id AS follower_id,
                                                    f.following,
                                                    following.account_id AS following_id,
                                                    f.state
                                                {_EDGE}
                                                WHERE
                                                    (f.follower = $1 AND following.account_id = ANY($2)) OR
                                                    (f.following = $1 AND follower.account_id = ANY($2))""",
                                            viewer,
                                            ids))


_instance: _Storage | None = None


async def init(config: dict) -> None:
    global _instance
    _instance = _Storage(await init_pool(config))


async def storage() -> _Storage:
    if _instance is None:
        raise RuntimeError("follows storage not initialised")
    return _instance

