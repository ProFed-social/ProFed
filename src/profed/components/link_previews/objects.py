# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from itertools import chain
from profed.core.persistence.projections import build_projection
from profed.topics import activities, resolved_activities
from profed.util import noop
from .extract import link_urls, object_url
from .storage import storage


async def remember_links(object_id: str, payload: dict) -> None:
    def get_id(obj):
        return obj, obj.get("id") if isinstance(obj, dict) else None

    async def store_links(obj, id):
        if isinstance(id, str):
            await (await storage()).replace_links(id, link_urls(obj))

    await store_links(*get_id((payload.get("activity") or {}).get("object")))


async def forget_links(object_id: str, payload: dict) -> None:
    url = object_url(payload.get("activity") or {})

    if url is not None:
        await (await storage()).forget_object(url)


def build_link_preview_projections():
    return chain.from_iterable(tuple(build_projection(topic=topic,
                                                      init=noop,
                                                      on_snapshot_item=noop,
                                                      on_message_type={"Create": remember_links,
                                                                       "Update": remember_links,
                                                                       "Delete": forget_links})
                                     for topic in (activities, resolved_activities)))


own_handle_events, own_rebuild, _, incoming_handle_events, incoming_rebuild, _ = build_link_preview_projections()

