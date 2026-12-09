# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import uuid
from typing import Dict, Optional
from profed.topics.common import RefreshResolutionEvent, resolution_states, validate_payload, validate_verb


def resolution_id(link_url: str, cycle: int, attempt: int, state: str) -> uuid.UUID:
    return uuid.uuid5(uuid.NAMESPACE_URL, f"link_previews#{link_url}#{cycle}#{attempt}#{state}")


def validate_link_preview_resolution_event(event_type: str, payload: Dict) -> Optional[Dict]:
    return (validate_payload(RefreshResolutionEvent, payload, "link_preview_resolution")
            if validate_verb(event_type, resolution_states(), "link_preview_resolution") else
            None)


def validate_link_preview_resolution_snapshot_item(item) -> Optional[Dict]:
    return None


topic = {"name": "link_preview_resolution",
         "verbs": resolution_states(),
         "validate": validate_link_preview_resolution_event,
         "snapshot_validate": validate_link_preview_resolution_snapshot_item}

