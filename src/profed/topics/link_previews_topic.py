# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from typing import Dict, Optional
from profed.topics.common import LinkPreviewEvent, validate_payload, validate_verb


def check_states() -> set:
    return {"fetched", "absent", "gone"}


def preview_states() -> set:
    return check_states() | {"deleted"}


def validate_link_previews_event(event_type: str, payload: Dict) -> Optional[Dict]:
    if not validate_verb(event_type, preview_states(), "link_previews"):
        return None

    return payload if event_type == "deleted" else validate_payload(LinkPreviewEvent, payload, "link_previews")


def validate_link_previews_snapshot_item(item) -> Optional[Dict]:
    return validate_payload(LinkPreviewEvent, item, "link_previews")


topic = {"name": "link_previews",
         "verbs": preview_states(),
         "validate": validate_link_previews_event,
         "snapshot_validate": validate_link_previews_snapshot_item}

