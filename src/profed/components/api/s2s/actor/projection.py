# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from profed.components.api.s2s.actor.storage import init as init_storage, storage
from profed.core.persistence.projections import build_projection
from profed.federation.local_actors import on_local_actors
from profed.identity import username_from_actor_url


async def init(config: dict) -> None:
    await init_storage(config)


def documents(topic: dict) -> tuple:
    async def schema() -> None:
        await (await storage()).ensure_schema()

    async def known(item: dict) -> None:
        await (await storage()).upsert(username_from_actor_url(item["id"]), item)

    async def described(object_id: str, payload: dict) -> None:
        await (await storage()).upsert(object_id, payload)

    async def deleted(object_id: str, payload: dict) -> None:
        await (await storage()).delete(object_id)

    return build_projection(topic=topic,
                            init=schema,
                            on_snapshot_item=known,
                            on_message_type={"created": described, "updated": described, "deleted": deleted})


handle_user_events, rebuild, reset_last_seen = on_local_actors(documents)

