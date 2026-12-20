# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import logging
from typing import Optional


logger = logging.getLogger(__name__)


def ignored(what: str, payload) -> None:
    logger.warning("Ignoring malformed oauth_codes %s: %r", what, payload)


def issued(payload) -> Optional[dict]:
    return (payload
            if (isinstance(payload, dict) and
                all(key in payload for key in ("client_id", "username", "id_token", "expires_at")) and
                isinstance(payload.get("organization", ""), str)) else
            None)


def validate_oauth_codes_event(event_type: str, payload) -> Optional[dict]:
    valid = (issued(payload) if event_type == "issued" else
             ({} if payload == {} else None) if event_type == "consumed" else
             None)
    return valid if valid is not None else ignored(f"event {event_type!r}", payload)


def validate_oauth_codes_snapshot_item(item) -> Optional[dict]:
    valid = issued(item)
    return valid if valid is not None else ignored("snapshot item", item)


topic = {"name": "oauth_codes",
         "validate": validate_oauth_codes_event,
         "snapshot_validate": validate_oauth_codes_snapshot_item}

