# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import uuid
from typing import Optional, Dict
from profed.topics.common import RefreshResolutionEvent, resolution_states, validate_payload, validate_verb
from pydantic import Field


class ReactionsResolutionEvent(RefreshResolutionEvent):
    object_url: str = Field(min_length=1)
    collection_url: str = ""
    stable_since: Optional[str] = None
    content_hash: Optional[str] = None


def claim_id(object_url: str, cycle: int, attempt: int) -> uuid.UUID:
    return uuid.uuid5(uuid.NAMESPACE_URL, f"reactions#{object_url}#{cycle}#{attempt}")


def resolution_id(object_url: str, cycle: int, attempt: int, state: str) -> uuid.UUID:
    return uuid.uuid5(uuid.NAMESPACE_URL, f"reactions#{object_url}#{cycle}#{attempt}#{state}")


def validate_reactions_resolution_event(event_type: str, payload: Dict) -> Optional[Dict]:
    return (validate_payload(ReactionsResolutionEvent, payload, "reactions_resolution")
            if validate_verb(event_type, resolution_states(), "reactions_resolution") else
            None)


def validate_reactions_resolution_snapshot_item(item) -> Optional[Dict]:
    return validate_payload(ReactionsResolutionEvent, item, "reactions_resolution")


topic = {"name": "reactions_resolution",
         "verbs": resolution_states(),
         "validate": validate_reactions_resolution_event,
         "snapshot_validate": validate_reactions_resolution_snapshot_item}

