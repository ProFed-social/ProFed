# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import logging
from typing import Optional

from profed.handles import is_organization_handle


logger = logging.getLogger(__name__)


def described(payload) -> Optional[dict]:
    return (payload
            if (isinstance(payload, dict) and
                isinstance(payload.get("preferredUsername"), str) and
                is_organization_handle(payload["preferredUsername"])) else
            None)


def ignored(what: str, payload) -> None:
    logger.warning("Ignoring malformed organization_actors %s: %r", what, payload)


def validate_organization_actors_event(event_type: str, payload) -> Optional[dict]:
    valid = (({} if payload == {} else None) if event_type == "deleted" else
             described(payload) if event_type in ("created", "updated") else
             None)
    return valid if valid is not None else ignored(f"event {event_type!r}", payload)


def validate_organization_actors_snapshot_item(item) -> Optional[dict]:
    valid = described(item)
    return valid if valid is not None else ignored("snapshot item", item)


def verbs() -> set[str]:
    return {"created", "updated", "deleted"}


topic = {"name": "organization_actors",
         "validate": validate_organization_actors_event,
         "snapshot_validate": validate_organization_actors_snapshot_item,
         "verbs": verbs()}

