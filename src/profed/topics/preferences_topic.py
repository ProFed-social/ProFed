# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import logging
from typing import Callable, Dict, Optional


logger = logging.getLogger(__name__)


def privacy_values() -> set[str]:
    return {"public", "unlisted", "private", "direct"}


def preference_keys() -> tuple[str, ...]:
    return ("privacy", "sensitive", "language")


def ignored_event(reason: str) -> None:
    logger.warning(f"Ignoring malformed preferences event: {reason}")


def ignored_snapshot_item(reason: str) -> None:
    logger.warning(f"Ignoring malformed preferences snapshot item: {reason}")


def validated_fields(payload, ignored: Callable[[str], None]) -> Optional[Dict]:
    def valid(key: str, value) -> bool:
        def or_ignored(fine: bool, reason: str) -> bool:
            return fine or bool(ignored(f"{reason}: {value!r}"))

        return (or_ignored(value in privacy_values(), "invalid privacy")
                if key == "privacy" else
                or_ignored(isinstance(value, bool), "sensitive must be a bool")
                if key == "sensitive" else
                or_ignored(value is None or isinstance(value, str), "language must be a string or null")
                if key == "language" else
                or_ignored(isinstance(value, str) and value != "", "person must be a name")
                if key == "person" else
                or_ignored(False, f"unknown field {key}"))

    return (ignored(f"payload is not a JSON object: {payload!r}")
            if not isinstance(payload, dict) else
            ignored(f"payload names no preference: {payload!r}")
            if not payload.keys() & set(preference_keys()) else
            dict(payload)
            if all(valid(key, value) for key, value in payload.items()) else
            None)


def validate_preferences_event(event_type: str, payload) -> Optional[Dict]:
    return (ignored_event(f"unknown event type {event_type!r}")
            if event_type != "updated" else
            validated_fields(payload, ignored_event))


def validate_preferences_snapshot_item(item) -> Optional[Dict]:
    def fields() -> dict:
        return {key: value for key, value in item.items() if key != "username"}

    return (ignored_snapshot_item(f"snapshot item is not a JSON object: {item!r}")
            if not isinstance(item, dict) else
            ignored_snapshot_item(f"snapshot item missing username: {item!r}")
            if not isinstance(item.get("username"), str) else
            item
            if not fields() or validated_fields(fields(), ignored_snapshot_item) is not None else
            None)


topic = {"name": "preferences",
         "validate": validate_preferences_event,
         "snapshot_validate": validate_preferences_snapshot_item}

