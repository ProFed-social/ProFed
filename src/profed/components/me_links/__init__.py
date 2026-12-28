# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio
import logging
from profed.core.readiness import Ready
from profed.federation.rounds import watch
from . import claims, guard, instance_key, local_actors, projection, remote_actors, storage, worker


logger = logging.getLogger(__name__)

using_schemata = ["me_links"]


async def MeLinks(config: dict, ready: Ready) -> None:
    await storage.init(config)
    await (await storage.storage()).ensure_schema()

    async def rebuild_state() -> None:
        await asyncio.gather(local_actors.rebuild(), remote_actors.rebuild(), projection.rebuild(), claims.rebuild())

    async with (await storage.storage()).batched():
        await asyncio.gather(instance_key.rebuild(), rebuild_state())

    ready()
    logger.info("me_links: projections rebuilt, tailing")

    worker.workers.start()

    await asyncio.gather(instance_key.handle_events(),
                         projection.handle_events(),
                         claims.handle_events(),
                         local_actors.handle_events(),
                         remote_actors.handle_events(),
                         watch("me_links", guard.sweep, config))

