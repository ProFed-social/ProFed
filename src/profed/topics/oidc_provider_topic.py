# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import logging
from typing import Dict, Optional


logger = logging.getLogger(__name__)

ENDPOINTS = ("issuer", "authorization_endpoint", "token_endpoint", "jwks_uri")


def is_configuration(document) -> bool:
    return isinstance(document, dict) and all(isinstance(document.get(name), str) for name in ENDPOINTS)


def is_key_set(document) -> bool:
    return (isinstance(document, dict) and
            isinstance(document.get("keys"), list) and
            all(isinstance(key, dict) for key in document["keys"]))


def checked(valid: bool, document, reason: str) -> Optional[Dict]:
    if not valid:
        logger.warning(f"Ignoring malformed oidc_provider event: {reason}: {document!r}")
        return None

    return document


def validate_oidc_provider_event(event_type: str, payload) -> Optional[Dict]:
    checks = {"configuration_fetched": is_configuration, "keys_fetched": is_key_set}

    return (checked(checks[event_type](payload), payload, f"{event_type} without its fields")
            if event_type in checks else
            checked(False, event_type, "unknown event type"))


def validate_oidc_provider_snapshot_item(item) -> Optional[Dict]:
    return checked(isinstance(item, dict) and
                   isinstance(item.get("issuer"), str) and
                   (item.get("configuration") is None or is_configuration(item["configuration"])) and
                   (item.get("keys") is None or is_key_set(item["keys"])),
                   item,
                   "snapshot item without its issuer or with a broken document")


topic = {"name":              "oidc_provider",
         "validate":          validate_oidc_provider_event,
         "snapshot_validate": validate_oidc_provider_snapshot_item}

