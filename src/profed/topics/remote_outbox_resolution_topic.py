# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import uuid
from typing import Dict, Optional
from profed.topics.common import RefreshResolutionEvent, resolution_states, validate_payload, validate_verb


class RemoteOutboxResolutionEvent(RefreshResolutionEvent):
    looked_at: Optional[str] = None


def resolution_id(actor_url: str, cycle: int, attempt: int, state: str) -> uuid.UUID:
    return uuid.uuid5(uuid.NAMESPACE_URL, f"remote_outboxes#{actor_url}#{cycle}#{attempt}#{state}")


def validate_remote_outbox_resolution_event(event_type: str, payload: Dict) -> Optional[Dict]:
    return (validate_payload(RemoteOutboxResolutionEvent, payload, "remote_outbox_resolution")
            if validate_verb(event_type, resolution_states(), "remote_outbox_resolution") else
            None)


def validate_remote_outbox_resolution_snapshot_item(item) -> Optional[Dict]:
    return None


topic = {"name": "remote_outbox_resolution",
         "verbs": resolution_states(),
         "validate": validate_remote_outbox_resolution_event,
         "snapshot_validate": validate_remote_outbox_resolution_snapshot_item}

