# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime, timezone
from typing import Optional

from profed.core.persistence.projections import build_projection, with_emitted_at, with_event_type
from profed.identity import is_local_actor_url, is_local_url, username_from_actor_url
from profed.models.activity_pub.audience import id_of
from profed.topics import followers, incoming_activities, organization_actors, person, remote_actors
from profed.topics.incoming_activities_topic import known_verbs
from profed.topics.statuses_topic import object_key_of
from profed.util import noop

from . import fetch
from .config import cfg
from .storage import storage


def kept_from(now: datetime) -> datetime:
    return now - cfg["lookback"] - cfg["min_wait"]


async def accepted(object_id: str, payload: dict, emitted_at: datetime) -> None:
    follower, following = object_id.split("|", 1)

    if is_local_actor_url(follower) and not is_local_url(following):
        await (await storage()).follow(username_from_actor_url(follower), following, emitted_at)


async def ended(object_id: str, payload: dict, emitted_at: datetime) -> None:
    follower, following = object_id.split("|", 1)

    if is_local_actor_url(follower):
        await (await storage()).unfollow(username_from_actor_url(follower), following)


handle_followers, rebuild_followers, _ = build_projection(topic=followers,
                                                          init=noop,
                                                          on_snapshot_item=noop,
                                                          on_message_type={"accepted": accepted,
                                                                           "rejected": ended,
                                                                           "deleted": ended},
                                                          event_handler_signature=with_emitted_at)


async def discovered(object_id: str, payload: dict) -> None:
    outbox_url = payload["actor_data"].get("outbox")

    if outbox_url and not is_local_url(payload["actor_url"]):
        await (await storage()).remember_outbox(payload["actor_url"], outbox_url)


handle_remote_actors, rebuild_remote_actors, _ = build_projection(topic=remote_actors,
                                                                  init=noop,
                                                                  on_snapshot_item=noop,
                                                                  on_message_type={"discovered": discovered})


async def arrived(event_type: str, object_id: str, payload: dict, emitted_at: datetime) -> None:
    actor_url: Optional[str] = id_of(payload["activity"].get("actor"))

    if payload["username"] and actor_url and not is_local_url(actor_url):
        await (await storage()).record_arrival(actor_url,
                                               payload["username"],
                                               (object_key_of(event_type, object_id, payload["activity"])
                                                if event_type in fetch.verbs() else
                                                None),
                                               emitted_at,
                                               cfg["min_wait"],
                                               kept_from(datetime.now(timezone.utc)))


handle_arrivals, rebuild_arrivals, _ = build_projection(topic=incoming_activities,
                                                        init=noop,
                                                        on_snapshot_item=noop,
                                                        on_message_type={verb: arrived for verb in known_verbs()},
                                                        event_handler_signature=with_event_type & with_emitted_at)


async def described(username: str, payload: dict) -> None:
    await (await storage()).remember_profile(username, payload)


async def removed(username: str, payload: dict) -> None:
    await (await storage()).forget_profile(username)


handle_people, rebuild_people, _ = build_projection(topic=person,
                                                    init=noop,
                                                    on_snapshot_item=noop,
                                                    on_message_type={"created": described,
                                                                     "updated": described,
                                                                     "deleted": removed})

handle_organizations, rebuild_organizations, _ = build_projection(topic=organization_actors,
                                                                  init=noop,
                                                                  on_snapshot_item=noop,
                                                                  on_message_type={"created": described,
                                                                                   "updated": described,
                                                                                   "deleted": removed})

