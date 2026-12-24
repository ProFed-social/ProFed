# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from typing import Any, Optional

from .attribution import attributed_ids
from .vocabulary import public_collection


def id_of(value: Any) -> Optional[str]:
    return value if isinstance(value, str) else value.get("id") if isinstance(value, dict) else None


def about_its_actor(activity: dict) -> bool:
    return id_of(activity.get("actor")) is not None and id_of(activity.get("object")) == id_of(activity.get("actor"))


def audience_of(activity: dict) -> set[str]:
    def parts() -> list[dict]:
        inner = activity.get("object")
        return [activity] + ([inner] if isinstance(inner, dict) else [])

    def named(value: Any) -> list:
        return value if isinstance(value, list) else [value]

    return {url
            for part in parts()
            for key in ("to", "cc")
            for url in named(part.get(key))
            if isinstance(url, str) and url}


def visibility_of(activity: dict) -> str:
    def written() -> dict:
        return activity["object"] if isinstance(activity.get("object"), dict) else activity

    def author() -> str:
        return activity.get("actor") or next(iter(attributed_ids(written().get("attributedTo"))), "")

    def seen_by(audience: set[str]) -> str:
        return ("public"
                if public_collection() in audience else
                "followers"
                if f"{author()}/followers" in audience else
                "direct")

    return seen_by(audience_of(activity))


def recipients_of(activity: dict) -> list[str]:
    return sorted({url
                   for url in audience_of(activity)
                   if url != public_collection() and not url.endswith("/followers")})

