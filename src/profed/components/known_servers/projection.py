# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime
from profed.core.persistence.projections import build_projection
from profed.identity import is_local_url
from profed.topics import known_servers as topic
from profed.util import noop
from .storage import storage


async def discovered(object_id: str, payload: dict) -> None:
    if not is_local_url(f"https://{object_id}/"):
        await (await storage()).remember_host(object_id)


async def checked(object_id: str, payload: dict) -> None:
    await (await storage()).record_check(object_id,
                                         datetime.fromisoformat(payload["checked_at"]),
                                         datetime.fromisoformat(payload["stable_since"]),
                                         payload.get("last_modified"),
                                         payload.get("etag"),
                                         payload.get("content_hash"))


async def lost(object_id: str, payload: dict) -> None:
    await (await storage()).forget_host(object_id)


handle_events, rebuild, _ = build_projection(topic=topic,
                                             init=noop,
                                             on_snapshot_item=noop,
                                             on_message_type={"discovered": discovered,
                                                              "updated": checked,
                                                              "lost": lost})

