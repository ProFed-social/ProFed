# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import hashlib
import json
from datetime import datetime

from profed.core.message_bus import message_bus
from profed.core.persistence.projections import build_projection, with_emitted_at, with_event_type
from profed.identity import is_local_url
from profed.topics import incoming_activities
from profed.topics.unknown_actors_topic import throttled_id
from profed.util import noop

from . import extract, storage


def version_of(activity: dict) -> str:
    return hashlib.sha256(json.dumps(activity["object"], sort_keys=True).encode()).hexdigest()


async def changed(event_type: str, object_id: str, payload: dict, emitted_at: datetime) -> None:
    async def reported(activity: dict, actor_url: str) -> None:
        async with message_bus().topic("unknown_actors").publish() as publish:
            await publish(event_type="changed_url",
                          object_id=actor_url,
                          payload={},
                          message_id=throttled_id(f"changed|{object_id}|{version_of(activity)}",
                                                  actor_url,
                                                  at=emitted_at))

    async def is_known(actor_url: str) -> bool:
        return not await (await storage.storage()).unknown_urls([actor_url])

    async def examined(activity: dict) -> None:
        actor_urls = extract.changed_actors(activity)
        if actor_urls and await is_known(actor_urls[0]):
            for actor_url in actor_urls:
                if not is_local_url(actor_url):
                    await reported(activity, actor_url)

    await examined({"type": event_type, **(payload.get("activity") or {})})


handle_events, _, _ = build_projection(topic=incoming_activities,
                                       init=noop,
                                       on_snapshot_item=noop,
                                       on_message_type={"Update": changed, "Move": changed},
                                       event_handler_signature=with_event_type & with_emitted_at)

