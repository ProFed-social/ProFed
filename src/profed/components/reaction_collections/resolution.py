# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime
from profed.core.persistence.projections import build_projection, with_emitted_at
from profed.topics import reactions_resolution
from profed.topics.common import resolution_states
from profed.util import noop
from .storage import storage


def _timestamp(payload: dict, key: str):
    return datetime.fromisoformat(payload[key]) if payload.get(key) else None


def recorded(state: str):
    async def record(object_id: str, payload: dict, emitted_at: datetime) -> None:
        await (await storage()).record_resolution(payload["object_url"],
                                                  payload.get("cycle", 0),
                                                  payload.get("attempt", 0),
                                                  state,
                                                  emitted_at,
                                                  _timestamp(payload, "next_due_at"),
                                                  _timestamp(payload, "stable_since"),
                                                  payload.get("content_hash"))

    return record


handle_events, rebuild, _ = build_projection(topic=reactions_resolution,
                                             init=noop,
                                             on_snapshot_item=noop,
                                             event_handler_signature=with_emitted_at,
                                             on_message_type={state: recorded(state)
                                                              for state in resolution_states()})

