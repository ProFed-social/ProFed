# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from profed.core.persistence.projections import build_projection
from profed.federation.local_actors import on_local_actors
from profed.identity import username_from_actor_url

from . import storage


async def init(config: dict) -> None:
    await storage.init(config)


def names(topic: dict) -> tuple:
    async def schema() -> None:
        await (await storage.storage()).ensure_schema()

    async def known(item: dict) -> None:
        await (await storage.storage()).named(username_from_actor_url(item["id"]), item["preferredUsername"])

    async def named(object_id: str, payload: dict) -> None:
        await (await storage.storage()).named(object_id, payload["preferredUsername"])

    async def deleted(object_id: str, payload: dict) -> None:
        await (await storage.storage()).deleted(object_id)

    return build_projection(topic=topic,
                            init=schema,
                            on_snapshot_item=known,
                            on_message_type={"created": named, "updated": named, "deleted": deleted})


handle_user_events, rebuild, reset_last_seen = on_local_actors(names)

