# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import logging
import uuid
from datetime import datetime, timezone

from profed.core.message_bus import message_bus
from profed.federation.refresh import refresh_interval
from profed.federation.rounds import Outcome, make_rounds
from profed.topics.incoming_activities_topic import canonical_incoming, publish_incoming
from profed.topics.remote_outbox_resolution_topic import resolution_id

from . import fetch
from .config import cfg
from .knock import knock
from .projections import kept_from
from .storage import storage


logger = logging.getLogger(__name__)


async def resolved(state: str, actor_url: str, payload: dict) -> bool:
    async with message_bus().topic("remote_outbox_resolution").publish() as emit:
        return (await emit(event_type=state,
                           object_id=actor_url,
                           payload=payload,
                           message_id=resolution_id(actor_url,
                                                    payload["cycle"],
                                                    payload["attempt"],
                                                    state))) is not None


def message_id_of(username: str, object_key: str) -> uuid.UUID:
    return uuid.uuid5(uuid.NAMESPACE_URL, f"remote_outboxes#{username}#{object_key}")


async def missed(actor_url: str, posts: list[fetch.Post]) -> list[tuple[fetch.Post, list[str]]]:
    async def lacking(followers: list[dict]) -> list[tuple[fetch.Post, list[str]]]:
        received = await (await storage()).received_by([follower["username"] for follower in followers],
                                                       [post.object_key for post in posts])

        return [(post, [follower["username"]
                        for follower in followers
                        if follower["followed_at"] <= post.published and
                        (follower["username"], post.object_key) not in received])
                for post in sorted(posts, key=lambda post: post.published)]

    return [(post, usernames)
            for post, usernames in await lacking(await (await storage()).followers_of(actor_url))
            if usernames]


async def hand_on(post: fetch.Post, usernames: list[str]) -> None:
    event_type, object_id, canonical = canonical_incoming(post.activity)

    for username in usernames:
        await publish_incoming(event_type, object_id, username, canonical, message_id_of(username, post.object_key))


async def catch_up(actor_url: str, posts: list[fetch.Post]) -> list[str]:
    async def handed_on(post: fetch.Post, usernames: list[str]) -> list[str]:
        completed = await fetch.complete(post, actor_url)

        if completed is None:
            return []

        await hand_on(completed, usernames)

        return usernames

    return [username
            for post, usernames in await missed(actor_url, posts)
            for username in await handed_on(post, usernames)]


async def look(turn: dict, now: datetime) -> Outcome:
    async def reading() -> fetch.Reading:
        try:
            return await fetch.posts_since(turn["actor_url"],
                                           turn["outbox_url"],
                                           max(turn["since"] - cfg["min_wait"], now - cfg["lookback"]))
        except Exception:
            logger.warning("remote_outboxes: could not read the outbox of %s", turn["actor_url"], exc_info=True)
            return fetch.Reading("failed")

    def next_look(found: int) -> datetime:
        return now + (cfg["min_wait"] if found > 0 else refresh_interval(now - turn["heard_at"], cfg))

    def reported(seen: fetch.Reading, found: int) -> Outcome:
        logger.info("remote_outboxes: read %d posts of %s, handed on %d and got %s",
                    len(seen.posts),
                    turn["actor_url"],
                    found,
                    seen.state)

        return Outcome(seen.state,
                       None if seen.state == "tombstone" else next_look(found),
                       seen.retry_after,
                       {"looked_at": now.isoformat()} if seen.state in ("succeeded", "not_found") else {})

    seen = await reading()
    reached = await catch_up(turn["actor_url"], seen.posts)

    if reached:
        await knock(turn["actor_url"], reached, now)

    return reported(seen, len(reached))


step, workers, submit_due = make_rounds("remote_outboxes", cfg, storage, resolved, look)


async def sweep() -> int:
    await (await storage()).forget_received(kept_from(datetime.now(timezone.utc)))

    return await submit_due()

