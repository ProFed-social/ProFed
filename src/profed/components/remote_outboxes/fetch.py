# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import logging
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

from profed.federation import pages
from profed.federation.authority import speaks_for_itself
from profed.models.activity_pub.audience import visibility_of
from profed.models.activity_pub.moments import moment_of
from profed.models.activity_pub.shapes import object_shape, shaped
from profed.topics.statuses_topic import object_key_of

from . import instance_key
from .config import cfg


logger = logging.getLogger(__name__)


def verbs() -> set[str]:
    return {"Create", "Announce"}


@dataclass(frozen=True)
class Post:
    object_key: str
    published: datetime
    activity: dict


@dataclass(frozen=True)
class Reading:
    state: str
    posts: list[Post] = field(default_factory=list)
    retry_after: Optional[str] = None


def published_at(activity: dict) -> Optional[datetime]:
    inner = activity.get("object")
    return moment_of((inner.get("published") if isinstance(inner, dict) else None) or activity.get("published"))


def post_of(entry, actor_url: str) -> Optional[Post]:
    def is_post(activity: dict) -> bool:
        return (activity.get("type") in verbs() and
                isinstance(activity.get("id"), str) and
                speaks_for_itself(actor_url, activity["type"], activity["id"], activity) and
                visibility_of(activity) != "direct")

    def read(activity: dict, key: Optional[str], published: Optional[datetime]) -> Optional[Post]:
        return Post(key, published, activity) if key is not None and published is not None else None

    def post(activity: dict) -> Optional[Post]:
        return (read(activity, object_key_of(activity["type"], activity["id"], activity), published_at(activity))
                if is_post(activity) else
                None)

    return post(shaped(entry, object_shape())) if isinstance(entry, dict) else None


def posts_of(items: list, actor_url: str) -> list[Post]:
    return [post for post in (post_of(entry, actor_url) for entry in items) if post is not None]


def older_than(items: list, start: datetime) -> bool:
    dates = [date for date in (published_at(entry) for entry in items if isinstance(entry, dict)) if date is not None]

    return bool(dates) and max(dates) <= start


async def document_at(url: str) -> tuple:
    return await pages.document_at(url, sign=instance_key.signer(), max_bytes=cfg["max_bytes"])


async def posts_since(actor_url: str, outbox_url: str, start: datetime) -> Reading:
    state, collection, asked = await document_at(outbox_url)

    if state != "succeeded":
        return Reading(state, retry_after=asked)

    items, following = pages.start_of(collection)
    total = pages.total_of(collection)
    seen = 0
    read_pages = 0
    found: list[Post] = []

    while True:
        found += [post for post in posts_of(items, actor_url) if post.published > start]
        seen += len(items)
        read_pages += 1

        if following is None or older_than(items, start) or pages.enough(seen, read_pages, total, cfg["max_pages"]):
            return Reading("succeeded", found)

        state, document, asked = await document_at(following)

        if state != "succeeded":
            return Reading("failed", retry_after=asked)

        items, following = pages.page_of(document)


async def complete(post: Post, actor_url: str) -> Optional[Post]:
    def with_object(state: str, document: dict) -> Optional[Post]:
        return (post_of({**post.activity, "object": document}, actor_url)
                if state == "succeeded" and document.get("id") == post.object_key else
                None)

    if post.activity["type"] != "Create" or isinstance(post.activity.get("object"), dict):
        return post

    state, document, _ = await document_at(post.object_key)

    return with_object(state, document)

