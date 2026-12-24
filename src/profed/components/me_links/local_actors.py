# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from profed.core.persistence.projections import build_projection
from profed.federation.local_actors import on_local_actors
from profed.identity import actor_url_from_username, profile_url_from_username
from profed.util import noop

from . import storage
from .extract import link_urls


async def changed(object_id: str, payload: dict) -> None:
    async def remembered(store, actor_url: str, profile_url: str) -> None:
        await store.remember_profile(actor_url, profile_url)
        await store.replace_links(actor_url, profile_url, link_urls(payload))

    await remembered(await storage.storage(),
                     actor_url_from_username(object_id),
                     payload.get("url") or profile_url_from_username(object_id))


async def deleted(object_id: str, payload: dict) -> None:
    await (await storage.storage()).forget_links(actor_url_from_username(object_id))
    await (await storage.storage()).forget_profiles(actor_url_from_username(object_id))


def projected(topic: dict) -> tuple:
    return build_projection(topic=topic,
                            init=noop,
                            on_snapshot_item=noop,
                            on_message_type={"created": changed, "updated": changed, "deleted": deleted})


handle_events, rebuild, _ = on_local_actors(projected)

