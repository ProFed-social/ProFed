# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from typing import Any, Optional
from urllib.parse import urlsplit


def attributed_ids(value: Any) -> list[str]:
    def identified(entry: Any) -> Optional[str]:
        return (entry
                if isinstance(entry, str) else
                entry.get("id")
                if isinstance(entry, dict) and isinstance(entry.get("id"), str) else
                None)

    return [found for found in map(identified, value if isinstance(value, list) else [value]) if found]


def origin(url: str) -> tuple[str, str]:
    try:
        return urlsplit(url).scheme.lower(), urlsplit(url).netloc.lower()
    except ValueError:
        return "", url


def credited(actor: str, value: Any) -> list[str]:
    def members(ids: list[str]) -> list[str]:
        return list(dict.fromkeys(entry for entry in ids[1:] if entry != actor and origin(entry) == origin(actor)))

    def listed(ids: list[str]) -> list[str]:
        return members(ids) if actor and ids and ids[0] == actor else []

    return listed(attributed_ids(value))

