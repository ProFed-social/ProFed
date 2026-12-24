# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from typing import Any, Optional

from profed.models.activity_pub.attribution import attributed_ids
from profed.models.activity_pub.audience import about_its_actor, id_of
from profed.models.activity_pub.moving import moving
from profed.models.activity_pub.shapes import listed
from profed.models.activity_pub.vocabulary import public_collection


def actor_object_verbs() -> tuple[str, ...]:
    return ("Follow", "Block", "Accept", "Reject", "Undo")


def parts_of(activity: dict) -> tuple[dict, dict]:
    return activity, activity["object"] if isinstance(activity.get("object"), dict) else {}


def changed_actors(activity: dict) -> tuple[str, ...]:
    return (tuple(attributed_ids(activity["actor"]))
            if activity.get("type") == "Update" and about_its_actor(activity) else
            moving(activity) or ())


def mentions_in(part: dict) -> list[dict]:
    return [tag for tag in listed(part.get("tag")) if isinstance(tag, dict) and tag.get("type") == "Mention"]


def actor_urls(activity: dict) -> set[str]:
    def audience(part: dict) -> list[str]:
        return [url
                for key in ("to", "cc")
                for url in listed(part.get(key))
                if isinstance(url, str) and url != public_collection() and not url.endswith("/followers")]

    def undone(obj: Any) -> Optional[str]:
        return obj.get("object") if isinstance(obj, dict) and activity.get("type") == "Undo" else None

    def named(obj: Any) -> list[Any]:
        return [id_of(activity.get("actor")),
                *(attributed_ids(obj.get("attributedTo")) if isinstance(obj, dict) else []),
                obj if isinstance(obj, str) and activity.get("type") in actor_object_verbs() else None,
                undone(obj)]

    return {url
            for url in (named(activity.get("object")) +
                        [tag.get("href") for part in parts_of(activity) for tag in mentions_in(part)] +
                        [url for part in parts_of(activity) for url in audience(part)])
            if isinstance(url, str) and url.startswith("https://")}


def accts(activity: dict) -> set[str]:
    return {name.lstrip("@")
            for part in parts_of(activity)
            for name in (tag.get("name") for tag in mentions_in(part))
            if isinstance(name, str) and "@" in name.lstrip("@")}

