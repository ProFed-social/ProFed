# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from typing import Awaitable, Callable, NoReturn, Optional

from profed.core.message_bus import message_bus
from profed.core.message_bus.source_key import source_key
from profed.core.persistence.base_storage import BaseStorage, init_pool
from profed.core.persistence.projections import build_projection, with_sequence_id
from profed.identity import acct_from_username, is_local_actor_url, username_from_actor_url
from profed.models.mastodon import Account
from profed.topics import activities, followers
from profed.util import noop


def count_of(row: Optional[dict]) -> int:
    return row["count"] if row else 0


class CountingStorage(BaseStorage):
    def __init__(self, pool, schema: str):
        super().__init__(pool)
        self.schema = schema

    async def ensure_schema(self) -> None:
        await self.execute(f"""CREATE UNLOGGED TABLE IF NOT EXISTS {self.schema}.edges
                                   (follower TEXT NOT NULL,
                                    following TEXT NOT NULL,
                                    PRIMARY KEY (follower, following))""")
        await self.execute(f"""CREATE UNLOGGED TABLE IF NOT EXISTS {self.schema}.statuses
                                   (username TEXT NOT NULL,
                                    status_id TEXT NOT NULL,
                                    PRIMARY KEY (username, status_id))""")

    async def add_edge(self, follower: str, following: str) -> bool:
        return await self.fetch_one(f"""INSERT INTO
                                            {self.schema}.edges
                                                (follower, following)
                                        VALUES
                                            ($1, $2)
                                        ON CONFLICT DO NOTHING
                                        RETURNING
                                            follower""",
                                    follower,
                                    following) is not None

    async def remove_edge(self, follower: str, following: str) -> bool:
        return await self.fetch_one(f"""DELETE FROM
                                            {self.schema}.edges
                                        WHERE
                                            follower = $1 AND
                                            following = $2
                                        RETURNING
                                            follower""",
                                    follower,
                                    following) is not None

    async def count_followers(self, actor_url: str) -> int:
        return count_of(await self.fetch_one(f"""SELECT
                                                      COUNT(*) AS count
                                                  FROM
                                                      {self.schema}.edges
                                                  WHERE
                                                      following = $1""",
                                             actor_url))

    async def count_following(self, actor_url: str) -> int:
        return count_of(await self.fetch_one(f"""SELECT
                                                      COUNT(*) AS count
                                                  FROM
                                                      {self.schema}.edges
                                                  WHERE
                                                      follower = $1""",
                                             actor_url))

    async def count_follows(self, actor_url: str) -> tuple[int, int]:
        row = await self.fetch_one(f"""SELECT
                                           COUNT(*) FILTER (WHERE following = $1) AS followers,
                                           COUNT(*) FILTER (WHERE follower = $1) AS following
                                       FROM
                                           {self.schema}.edges
                                       WHERE
                                           follower = $1 OR
                                           following = $1""",
                                   actor_url)
        return (row["followers"], row["following"]) if row else (0, 0)

    async def add_status(self, username: str, status_id: str) -> bool:
        return await self.fetch_one(f"""INSERT INTO
                                            {self.schema}.statuses
                                                (username, status_id)
                                        VALUES
                                            ($1, $2)
                                        ON CONFLICT DO NOTHING
                                        RETURNING
                                            username""",
                                    username,
                                    status_id) is not None

    async def remove_status(self, username: str, status_id: str) -> bool:
        return await self.fetch_one(f"""DELETE FROM
                                            {self.schema}.statuses
                                        WHERE
                                            username = $1 AND
                                            status_id = $2
                                        RETURNING
                                            username""",
                                    username,
                                    status_id) is not None

    async def count_statuses(self, username: str) -> int:
        return count_of(await self.fetch_one(f"""SELECT
                                                      COUNT(*) AS count
                                                  FROM
                                                      {self.schema}.statuses
                                                  WHERE
                                                      username = $1""",
                                             username))


def counting_storage(schema: str) -> tuple:
    held: dict = {}

    def missing() -> NoReturn:
        raise RuntimeError(f"{schema} storage not initialised")

    async def init(config: dict) -> None:
        held["storage"] = CountingStorage(await init_pool(config), schema)

    async def storage() -> CountingStorage:
        return held["storage"] if "storage" in held else missing()

    return init, storage


def actor_types() -> set[str]:
    return {"Person", "Service", "Group", "Organization", "Application"}


def actor_accounts(topic: dict, store: Callable[[], Awaitable[CountingStorage]], owns: Callable[[str], bool]) -> tuple:
    async def published(event_type: str, username: str, payload: dict, message_id) -> None:
        async with message_bus().topic("accounts").publish() as publish:
            await publish(event_type=event_type, object_id=username, payload=payload, message_id=message_id)

    async def counted(account: Account, username: str) -> Account:
        counts = await store()
        account.followers_count, account.following_count = await counts.count_follows(account.uri)
        account.statuses_count = await counts.count_statuses(username)
        return account

    def account_of(actor: dict) -> Account:
        return Account.from_actor(actor,
                                  acct=acct_from_username(actor["preferredUsername"]),
                                  uri=actor["id"],
                                  url=actor.get("url") or actor["id"])

    def described(event_type: str) -> Callable[[str, dict, int], Awaitable[None]]:
        async def emitted(object_id: str, payload: dict, sequence_id: int) -> None:
            await published(event_type,
                            object_id,
                            (await counted(account_of(payload), object_id)).model_dump(),
                            source_key(topic["name"]).message_id(sequence_id))

        return emitted

    async def deleted(object_id: str, payload: dict, sequence_id: int) -> None:
        await published("deleted", object_id, {}, source_key(topic["name"]).message_id(sequence_id))

    def own(actor_url: str) -> Optional[str]:
        username = username_from_actor_url(actor_url) if is_local_actor_url(actor_url) else None
        return username if username is not None and owns(username) else None

    async def edge_changed(follower: str, following: str, sequence_id: int) -> None:
        counts = await store()
        followed = own(following)
        following_one = own(follower)

        if followed is not None:
            await published("followers_changed",
                            followed,
                            {"count": await counts.count_followers(following)},
                            source_key("followers").message_id(sequence_id))
        if following_one is not None:
            await published("following_changed",
                            following_one,
                            {"count": await counts.count_following(follower)},
                            source_key("followers:following").message_id(sequence_id))

    async def accepted(object_id: str, payload: dict, sequence_id: int) -> None:
        follower, following = object_id.split("|", 1)
        if await (await store()).add_edge(follower, following):
            await edge_changed(follower, following, sequence_id)

    async def unfollowed(object_id: str, payload: dict, sequence_id: int) -> None:
        follower, following = object_id.split("|", 1)
        if await (await store()).remove_edge(follower, following):
            await edge_changed(follower, following, sequence_id)

    async def status_changed(username: str, status_id: Optional[str], present: bool, sequence_id: int) -> None:
        async def recount(counts: CountingStorage, status: str) -> None:
            if await (counts.add_status if present else counts.remove_status)(username, status):
                await published("statuses_changed",
                                username,
                                {"count": await counts.count_statuses(username)},
                                source_key("activities").message_id(sequence_id))

        if status_id is not None and owns(username):
            await recount(await store(), status_id)

    def status_of(activity: dict) -> Optional[str]:
        target = activity.get("object")
        return target.get("id") if isinstance(target, dict) else target

    def about_an_actor(activity: dict) -> bool:
        target = activity.get("object")
        return isinstance(target, dict) and target.get("type") in actor_types()

    def actor_deleted_itself(activity: dict) -> bool:
        return activity.get("actor") is not None and activity.get("actor") == activity.get("object")

    async def status_created(object_id: str, payload: dict, sequence_id: int) -> None:
        if not about_an_actor(payload["activity"]):
            await status_changed(payload["username"], status_of(payload["activity"]), True, sequence_id)

    async def status_announced(object_id: str, payload: dict, sequence_id: int) -> None:
        await status_changed(payload["username"], object_id, True, sequence_id)

    async def status_deleted(object_id: str, payload: dict, sequence_id: int) -> None:
        if not actor_deleted_itself(payload["activity"]):
            await status_changed(payload["username"], status_of(payload["activity"]), False, sequence_id)

    actor_events, _, _ = build_projection(topic=topic,
                                          init=noop,
                                          on_snapshot_item=noop,
                                          on_message_type={"created": described("created"),
                                                           "updated": described("updated"),
                                                           "deleted": deleted},
                                          event_handler_signature=with_sequence_id)
    follower_events, _, _ = build_projection(topic=followers,
                                             init=noop,
                                             on_snapshot_item=noop,
                                             on_message_type={"accepted": accepted, "deleted": unfollowed},
                                             event_handler_signature=with_sequence_id)
    status_events, _, _ = build_projection(topic=activities,
                                           init=noop,
                                           on_snapshot_item=noop,
                                           on_message_type={"Create": status_created,
                                                            "Announce": status_announced,
                                                            "Delete": status_deleted},
                                           event_handler_signature=with_sequence_id)
    return actor_events, follower_events, status_events

