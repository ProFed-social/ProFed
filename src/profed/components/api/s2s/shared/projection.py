# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from typing import Awaitable, Callable

from profed.core.persistence.projections import build_projection
from profed.federation.local_actors import on_local_actors
from profed.identity import username_from_actor_url


def build_actor_projection(storage: Callable[[], Awaitable]) -> tuple:
    def build(topic: dict) -> tuple:
        async def schema() -> None:
            await (await storage()).ensure_schema()

        async def known(item: dict) -> None:
            await (await storage()).add(username_from_actor_url(item["id"]))

        async def created(object_id: str, payload: dict) -> None:
            await (await storage()).add(object_id)

        async def deleted(object_id: str, payload: dict) -> None:
            await (await storage()).delete(object_id)

        return build_projection(topic=topic,
                                init=schema,
                                on_snapshot_item=known,
                                on_message_type={"created": created, "deleted": deleted})

    return on_local_actors(build)

