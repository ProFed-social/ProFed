# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio
import logging
from profed.core.readiness import Ready
from profed.federation.rounds import watch
from . import claims, guard, objects, previews, storage, worker


logger = logging.getLogger(__name__)

using_schemata = ["link_previews"]


async def LinkPreviews(config: dict, ready: Ready) -> None:
    await storage.init(config)
    await (await storage.storage()).ensure_schema()

    async with (await storage.storage()).batched():
        await asyncio.gather(objects.own_rebuild(), objects.incoming_rebuild(), previews.rebuild(), claims.rebuild())

    ready()
    logger.info("link_previews: projections rebuilt, tailing")

    worker.workers.start()

    await asyncio.gather(objects.own_handle_events(),
                         objects.incoming_handle_events(),
                         previews.handle_events(),
                         claims.handle_events(),
                         watch("link_previews", guard.sweep, config))

