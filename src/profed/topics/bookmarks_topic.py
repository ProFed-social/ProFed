# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import logging
from typing import Dict, Optional

from profed.core.message_bus import message_bus


logger = logging.getLogger(__name__)


def event_verbs() -> tuple[str, ...]:
    return ("added", "removed")


def ignored(reason: str) -> None:
    logger.warning(f"Ignoring malformed bookmarks event: {reason}")


def named(payload: Dict, key: str) -> Optional[str]:
    value = payload.get(key)
    return value if isinstance(value, str) and value else None


def marks(item: Dict) -> bool:
    return all(named(item, key) for key in ("actor_url", "object_url"))


def bookmark_id(actor_url: str, object_url: str) -> str:
    return f"{actor_url}|{object_url}"


def validate_bookmarks_event(event_type: str, payload: Dict) -> Optional[Dict]:
    return (ignored(f"unknown event type {event_type!r}")
            if event_type not in event_verbs() else
            ignored(f"payload not a dict: {payload!r}")
            if not isinstance(payload, dict) else
            ignored(f"no usable actor_url and object_url: {payload!r}")
            if not marks(payload) else
            payload)


def validate_bookmarks_snapshot_item(item) -> Optional[Dict]:
    return item if isinstance(item, dict) and marks(item) else None


async def publish_bookmark(event_type: str, actor_url: str, object_url: str, **recorded: str) -> None:
    async with message_bus().topic("bookmarks").publish() as publish:
        await publish(event_type=event_type,
                      object_id=bookmark_id(actor_url, object_url),
                      payload={"actor_url": actor_url, "object_url": object_url, **recorded})


topic = {"name": "bookmarks",
         "validate": validate_bookmarks_event,
         "snapshot_validate": validate_bookmarks_snapshot_item}

