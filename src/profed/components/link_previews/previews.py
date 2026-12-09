# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime
from profed.core.persistence.projections import build_projection
from profed.topics import link_previews as topic
from profed.topics.link_previews_topic import check_states
from profed.util import noop
from .storage import storage


def preview_handler(state: str):
    async def record(object_id: str, payload: dict) -> None:
        await (await storage()).record_preview(object_id,
                                               state,
                                               payload.get("card"),
                                               datetime.fromisoformat(payload["checked_at"]),
                                               datetime.fromisoformat(payload["stable_since"]),
                                               payload.get("last_modified"),
                                               payload.get("etag"),
                                               payload.get("content_hash"))

    return record


async def forget(object_id: str, payload: dict) -> None:
    await (await storage()).forget_preview(object_id)


def handlers() -> dict:
    return {**{state: preview_handler(state) for state in check_states()}, "deleted": forget}


handle_events, rebuild, _ = build_projection(topic=topic, init=noop, on_snapshot_item=noop, on_message_type=handlers())

