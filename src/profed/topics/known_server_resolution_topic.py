# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import uuid
from typing import Dict, Optional
from profed.topics.common import RefreshResolutionEvent, resolution_states, validate_payload, validate_verb


def resolution_id(host: str, cycle: int, attempt: int, state: str) -> uuid.UUID:
    return uuid.uuid5(uuid.NAMESPACE_URL, f"known_servers#{host}#{cycle}#{attempt}#{state}")


def validate_known_server_resolution_event(event_type: str, payload: Dict) -> Optional[Dict]:
    return (validate_payload(RefreshResolutionEvent, payload, "known_server_resolution")
            if validate_verb(event_type, resolution_states(), "known_server_resolution") else
            None)


def validate_known_server_resolution_snapshot_item(item) -> Optional[Dict]:
    return None


topic = {"name": "known_server_resolution",
         "verbs": resolution_states(),
         "validate": validate_known_server_resolution_event,
         "snapshot_validate": validate_known_server_resolution_snapshot_item}

