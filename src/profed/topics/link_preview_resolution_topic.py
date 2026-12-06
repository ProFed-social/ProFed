# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import uuid
from typing import Dict, Optional
from profed.topics.common import LinkPreviewClaimEvent, validate_payload, validate_verb


def claim_id(link_url: str, cycle: int, attempt: int) -> uuid.UUID:
    return uuid.uuid5(uuid.NAMESPACE_URL, f"link_previews#{link_url}#{cycle}#{attempt}")


def validate_link_preview_resolution_event(event_type: str, payload: Dict) -> Optional[Dict]:
    if not validate_verb(event_type, {"claimed"}, "link_preview_resolution"):
        return None

    return validate_payload(LinkPreviewClaimEvent, payload, "link_preview_resolution")


def validate_link_preview_resolution_snapshot_item(item) -> Optional[Dict]:
    return None


topic = {"name": "link_preview_resolution",
         "validate": validate_link_preview_resolution_event,
         "snapshot_validate": validate_link_preview_resolution_snapshot_item}

