# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import uuid
from typing import Dict, Optional
from profed.topics.common import MeLinkClaimEvent, validate_payload, validate_verb


def claim_id(actor_url: str, link_url: str, cycle: int, attempt: int) -> uuid.UUID:
    return uuid.uuid5(uuid.NAMESPACE_URL, f"me_links#{actor_url}#{link_url}#{cycle}#{attempt}")


def validate_me_link_resolution_event(event_type: str, payload: Dict) -> Optional[Dict]:
    if not validate_verb(event_type, {"claimed"}, "me_link_resolution"):
        return None

    return validate_payload(MeLinkClaimEvent, payload, "me_link_resolution")


def validate_me_link_resolution_snapshot_item(item) -> Optional[Dict]:
    return None


topic = {"name": "me_link_resolution",
         "validate": validate_me_link_resolution_event,
         "snapshot_validate": validate_me_link_resolution_snapshot_item}

