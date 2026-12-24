# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime

from profed.core.persistence.projections import build_projection, with_emitted_at
from profed.identity import actor_url_from_username, is_local_url
from profed.models.activity_pub.moving import also_known_as, moved_to, moving
from profed.topics import followers, incoming_activities, remote_actors
from profed.util import noop

from . import storage
from .following import settled


async def requested(object_id: str, payload: dict, emitted_at: datetime) -> None:
    follower, following = object_id.split("|", 1)

    if is_local_url(follower):
        await (await storage.storage()).followed(follower, following, None, payload.get("follow_activity_id"))


async def accepted(object_id: str, payload: dict, emitted_at: datetime) -> None:
    follower, following = object_id.split("|", 1)

    if is_local_url(follower):
        await (await storage.storage()).followed(follower, following, emitted_at, payload.get("follow_activity_id"))


async def ended(object_id: str, payload: dict, emitted_at: datetime) -> None:
    await (await storage.storage()).unfollowed(*object_id.split("|", 1))


async def discovered(object_id: str, payload: dict) -> None:
    actor = payload.get("actor_data") or {}
    await (await storage.storage()).described(payload["actor_url"], moved_to(actor), also_known_as(actor))

    if moved_to(actor) is not None or also_known_as(actor):
        await settled(payload["actor_url"])


async def moved(object_id: str, payload: dict, emitted_at: datetime) -> None:
    between = moving({"type": "Move", **payload["activity"]})

    if between is not None:
        await (await storage.storage()).announced(object_id,
                                                  actor_url_from_username(payload["username"]),
                                                  *between,
                                                  emitted_at)
        await settled(between[0])


handle_followers, rebuild_followers, _ = build_projection(topic=followers,
                                                          init=noop,
                                                          on_snapshot_item=noop,
                                                          on_message_type={"requested": requested,
                                                                           "accepted": accepted,
                                                                           "rejected": ended,
                                                                           "deleted": ended},
                                                          event_handler_signature=with_emitted_at)

handle_actors, rebuild_actors, _ = build_projection(topic=remote_actors,
                                                    init=noop,
                                                    on_snapshot_item=noop,
                                                    on_message_type={"discovered": discovered})

handle_moves, rebuild_moves, _ = build_projection(topic=incoming_activities,
                                                  init=noop,
                                                  on_snapshot_item=noop,
                                                  on_message_type={"Move": moved},
                                                  event_handler_signature=with_emitted_at)

