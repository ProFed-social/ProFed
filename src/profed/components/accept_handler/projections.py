# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime

from profed.core.persistence.projections import build_projection, with_emitted_at, with_event_type, with_sequence_id
from profed.identity import is_local_url
from profed.topics import followers, incoming_activities
from profed.util import noop

from . import storage
from .answers import follow_of, rejected, settled


async def requested(object_id: str, payload: dict, emitted_at: datetime) -> None:
    follower, following = object_id.split("|", 1)

    if is_local_url(follower):
        await (await storage.storage()).requested(follower, following, emitted_at)
        await settled(follower, following)


async def closed(object_id: str, payload: dict, emitted_at: datetime) -> None:
    await (await storage.storage()).closed(*object_id.split("|", 1))


async def answered(event_type: str, object_id: str, payload: dict, emitted_at: datetime, sequence_id: int) -> None:
    follow = follow_of(event_type, object_id, payload)

    if follow is not None and event_type == "Accept":
        await (await storage.storage()).accepted(*follow, sequence_id, emitted_at)
        await settled(*follow)
    elif follow is not None:
        await rejected(*follow, sequence_id)


handle_followers, rebuild_followers, _ = build_projection(topic=followers,
                                                          init=noop,
                                                          on_snapshot_item=noop,
                                                          on_message_type={"requested": requested,
                                                                           "accepted": closed,
                                                                           "rejected": closed,
                                                                           "deleted": closed},
                                                          event_handler_signature=with_emitted_at)

handle_answers, rebuild_answers, _ = build_projection(topic=incoming_activities,
                                                      init=noop,
                                                      on_snapshot_item=noop,
                                                      on_message_type={"Accept": answered, "Reject": answered},
                                                      event_handler_signature=(with_event_type &
                                                                               with_emitted_at &
                                                                               with_sequence_id))

