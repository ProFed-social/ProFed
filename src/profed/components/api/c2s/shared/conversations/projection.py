# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime

from profed.components.api.c2s.shared.statuses.position import placed
from profed.core.persistence.projections import build_projection, with_emitted_at
from profed.topics import timeline
from .storage import init as init_storage, storage


async def init(config: dict) -> None:
    await init_storage(config)


async def _init() -> None:
    await (await storage()).ensure_schema()


async def _record(message_url: str, actor_url: str, status: dict) -> None:
    if status.get("visibility") != "direct":
        return
    await (await storage()).record(message_url,
                                   status.get("in_reply_to_id"),
                                   datetime.fromisoformat(status["created_at"]),
                                   status["id"],
                                   actor_url,
                                   [mention["url"] for mention in status.get("mentions", [])])


async def _apply_item(data: dict) -> None:
    await _record(data["status_id"], data.get("actor_url", ""), data["status"])


async def _on_store(object_id: str, payload: dict, emitted_at: datetime) -> None:
    await _apply_item(placed(payload, emitted_at))


handle_events, rebuild, _ = build_projection(topic=timeline,
                                             init=_init,
                                             on_snapshot_item=_apply_item,
                                             on_message_type={"Create": _on_store, "Update": _on_store},
                                             event_handler_signature=with_emitted_at)

