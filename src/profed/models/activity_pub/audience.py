# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from .vocabulary import public_collection


def audience_of(activity: dict) -> set[str]:
    def parts() -> list[dict]:
        inner = activity.get("object")
        return [activity] + ([inner] if isinstance(inner, dict) else [])

    return {url
            for part in parts()
            for key in ("to", "cc")
            for url in (part.get(key) or [])}


def visibility_of(activity: dict) -> str:
    def author() -> str:
        inner = activity.get("object")
        return (activity.get("actor") or (inner.get("attributedTo") if isinstance(inner, dict) else None) or "")

    audience = audience_of(activity)
    return ("public"
            if public_collection() in audience else
            "followers"
            if f"{author()}/followers" in audience else
            "direct")


def recipients_of(activity: dict) -> list[str]:
    return sorted({url
                   for url in audience_of(activity)
                   if url != public_collection() and not url.endswith("/followers")})

