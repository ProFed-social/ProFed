# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import logging
import uuid
from datetime import datetime, timezone
from typing import Optional, Dict


logger = logging.getLogger(__name__)


def known_events() -> tuple[str, ...]:
    return "discovered_acct", "discovered_url", "changed_url"


def request_window() -> int:
    return 3600


def throttled_id(source: str, name: str, window: Optional[int] = None, at: Optional[datetime] = None) -> uuid.UUID:
    def period(moment: datetime) -> int:
        return int(moment.timestamp()) // (window or request_window())

    return uuid.uuid5(uuid.NAMESPACE_URL, f"{source}#{name}#{period(at or datetime.now(timezone.utc))}")


def _ignore(msg):
    return f"Ignoring malformed unknown_actors event: {msg}"


def validate_unknown_actors_event(event_type: str, payload: Dict) -> Optional[Dict]:
    if event_type not in known_events():
        logger.warning(_ignore(f"unknown event type {event_type!r}"))
        return None

    if not isinstance(payload, dict):
        logger.warning(_ignore(f"payload not a dict: {payload!r}"))
        return None

    return payload


def validate_unknown_actors_snapshot_item(item) -> Optional[Dict]:
    if not isinstance(item, dict):
        logger.warning(_ignore(f"snapshot item not a dict: {item!r}"))
        return None

    return item


topic = {"name": "unknown_actors",
         "validate": validate_unknown_actors_event,
         "snapshot_validate": validate_unknown_actors_snapshot_item}

