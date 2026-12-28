# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from dataclasses import dataclass
from typing import Optional
from profed.federation import pages
from profed.models.activity_pub.shapes import object_shape, shaped
from profed.topics.incoming_activities_topic import reaction_verbs
from profed.topics.statuses_topic import inner_object_id


PREFERRED = ("emojiReactions", "likes")


@dataclass
class Reading:
    state: str
    entries: int = 0
    content_hash: Optional[str] = None
    retry_after: Optional[str] = None
    last_modified: Optional[str] = None
    etag: Optional[str] = None


def collection_url(obj: dict) -> Optional[str]:
    return pages.url_of(obj, PREFERRED)


def classify(response) -> str:
    return ("succeeded"
            if response.is_success else
            "tombstone"
            if response.status_code == 410 else
            "not_found"
            if response.status_code == 404 else
            "failed")


def retry_hint(response) -> Optional[str]:
    return None if response.is_success else response.headers.get("retry-after")


def is_reaction_of(item: dict, object_url: str) -> bool:
    return (item.get("type") in reaction_verbs() and
            isinstance(item.get("id"), str) and
            isinstance(item.get("actor"), str) and
            bool(item.get("id")) and
            bool(item.get("actor")) and
            inner_object_id(item.get("object")) == object_url)


def reactions_of(items: list, object_url: str) -> list:
    return [item
            for item in (shaped(entry, object_shape()) for entry in items if isinstance(entry, dict))
            if is_reaction_of(item, object_url)]

