# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import uuid
from typing import Dict, Optional
from profed.topics.common import RefreshResolutionEvent, resolution_states, validate_payload, validate_verb


def resolution_id(actor_url: str, link_url: str, cycle: int, attempt: int, state: str) -> uuid.UUID:
    return uuid.uuid5(uuid.NAMESPACE_URL, f"me_links#{actor_url}#{link_url}#{cycle}#{attempt}#{state}")


def validate_me_link_resolution_event(event_type: str, payload: Dict) -> Optional[Dict]:
    return (validate_payload(RefreshResolutionEvent, payload, "me_link_resolution")
            if validate_verb(event_type, resolution_states(), "me_link_resolution") else
            None)


def validate_me_link_resolution_snapshot_item(item) -> Optional[Dict]:
    return None


topic = {"name": "me_link_resolution",
         "verbs": resolution_states(),
         "validate": validate_me_link_resolution_event,
         "snapshot_validate": validate_me_link_resolution_snapshot_item}

