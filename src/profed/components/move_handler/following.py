# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from uuid import NAMESPACE_URL, UUID, uuid5

from profed.core.message_bus import message_bus
from profed.identity import username_from_actor_url

from . import storage


def step_of(move: dict, step: str) -> UUID:
    return uuid5(NAMESPACE_URL, f"{move['activity_id']}#{move['follower']}#{step}")


async def acted(move: dict, step: str, event_type: str, activity_id: str, activity: dict) -> None:
    async with message_bus().topic("raw_activities").publish() as publish:
        await publish(event_type=event_type,
                      object_id=activity_id,
                      payload={"username": username_from_actor_url(move["follower"]), "activity": activity},
                      message_id=step_of(move, step))


async def related(move: dict, step: str, event_type: str, following: str, **details: str) -> None:
    async with message_bus().topic("followers").publish() as publish:
        await publish(event_type=event_type,
                      object_id=f"{move['follower']}|{following}",
                      payload=details,
                      message_id=step_of(move, step))


async def followed(move: dict) -> None:
    async def requested(follow_id: str) -> None:
        await related(move, "follow", "requested", move["target"], follow_activity_id=follow_id)
        await acted(move, "follow", "Follow", follow_id, {"actor": move["follower"], "object": move["target"]})

    await requested(f"{move['follower']}#follows/{step_of(move, 'follow')}")


async def unfollowed(move: dict) -> None:
    await acted(move,
                "unfollow",
                "Undo",
                f"{move['follower']}#unfollows/{step_of(move, 'unfollow')}",
                {"actor": move["follower"],
                 "object": {"id": move["follow_activity_id"] or f"{move['follower']}#follows/unknown",
                            "type": "Follow",
                            "actor": move["follower"],
                            "object": move["source"]}})
    await related(move, "unfollow", "deleted", move["source"])


async def settled(actor_url: str) -> None:
    for move in await (await storage.storage()).confirmed(actor_url):
        if not move["follows_target"]:
            await followed(move)
        await unfollowed(move)

