# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import logging
from typing import Optional


logger = logging.getLogger(__name__)


def ignored(what: str, payload) -> None:
    logger.warning("Ignoring malformed oauth_tokens %s: %r", what, payload)


def issued(payload) -> Optional[dict]:
    return (payload
            if (isinstance(payload, dict) and
                all(key in payload for key in ("username", "client_id")) and
                all(isinstance(payload.get(key, ""), str) for key in ("organization", "via"))) else
            None)


def validate_oauth_tokens_event(event_type: str, payload) -> Optional[dict]:
    valid = (issued(payload) if event_type == "issued" else
             ({} if payload == {} else None) if event_type == "revoked" else
             None)
    return valid if valid is not None else ignored(f"event {event_type!r}", payload)


def validate_oauth_tokens_snapshot_item(item) -> Optional[dict]:
    valid = issued(item)
    return valid if valid is not None else ignored("snapshot item", item)


topic = {"name": "oauth_tokens",
         "validate": validate_oauth_tokens_event,
         "snapshot_validate": validate_oauth_tokens_snapshot_item}

