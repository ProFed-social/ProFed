# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime
from profed.core.persistence.projections import build_projection, with_emitted_at
from profed.topics import me_link_resolution as topic
from profed.topics.common import resolution_states
from profed.topics.me_links_topic import link_parts
from profed.util import noop
from .storage import storage


def due_at(payload: dict):
    return datetime.fromisoformat(payload["next_due_at"]) if payload.get("next_due_at") else None


def recorded(state: str):
    async def record(object_id: str, payload: dict, emitted_at) -> None:
        await (await storage()).record_resolution(*link_parts(object_id),
                                                  payload["cycle"],
                                                  payload["attempt"],
                                                  state,
                                                  emitted_at,
                                                  due_at(payload))

    return record


handle_events, rebuild, _ = build_projection(topic=topic,
                                             init=noop,
                                             on_snapshot_item=noop,
                                             event_handler_signature=with_emitted_at,
                                             on_message_type={state: recorded(state)
                                                              for state in resolution_states()})

