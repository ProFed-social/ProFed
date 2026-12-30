# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import logging
from typing import Dict, Optional

from profed.models import MediaObject


logger = logging.getLogger(__name__)


def _ignore(msg: str) -> str:
    return f"Ignoring malformed media event: {msg}"


def _validate_uploaded(payload: dict) -> Optional[Dict]:
    try:
        return MediaObject.model_validate(payload).model_dump(exclude_none=True)
    except Exception as exc:
        logger.warning(_ignore(f"uploaded has invalid payload: {payload!r}; {exc}"))
        return None


def _validate_deleted(payload: dict) -> Optional[Dict]:
    def by_somebody() -> bool:
        return payload.keys() == {"person"} and isinstance(payload["person"], str) and payload["person"] != ""

    if payload != {} and not by_somebody():
        logger.warning(_ignore(f"deleted may only name a person: {payload!r}"))
        return None

    return payload


def validated_description(payload: dict) -> Optional[Dict]:
    if "description" not in payload or not isinstance(payload["description"], str | None):
        logger.warning(_ignore(f"described needs a text or nothing: {payload!r}"))
        return None

    return payload


def _validate_variants_added(payload: dict) -> Optional[Dict]:
    for variant_name, variant_data in payload.items():
        if not isinstance(variant_name, str) or not variant_name:
            logger.warning(_ignore(f"invalid variant name: {variant_name!r}"))
            return None

        if not isinstance(variant_data, dict):
            logger.warning(_ignore(f"variant {variant_name} data not a dict: {variant_data!r}"))
            return None

        missing = {"url", "width", "height", "content_type"} - variant_data.keys()
        if missing:
            logger.warning(_ignore(f"variant {variant_name} missing fields {missing}"))
            return None

    return payload


def validate_media_event(event_type: str, payload: Dict) -> Optional[Dict]:
    if not isinstance(payload, dict):
        logger.warning(_ignore(f"payload not a dict: {payload!r}"))
        return None

    validators = {"uploaded": _validate_uploaded,
                  "described": validated_description,
                  "deleted": _validate_deleted,
                  "variants_added": _validate_variants_added}
    if event_type not in validators:
        logger.warning(_ignore(f"unknown event type {event_type!r}"))
        return None

    return validators[event_type](payload)


def validate_media_snapshot_item(item) -> Optional[Dict]:
    if not isinstance(item, dict) or "file_id" not in item:
        logger.warning(_ignore(f"invalid snapshot item: {item!r}"))
        return None

    return item


topic = {"name": "media", "validate": validate_media_event, "snapshot_validate": validate_media_snapshot_item}

