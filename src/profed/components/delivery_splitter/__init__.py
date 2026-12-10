# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio
import logging
from profed.core.readiness import Ready
from . import storage
from .projections import followers_handle_events, followers_rebuild
from .translator import handle_events as activities_handle_events, rebuild as activities_rebuild


logger = logging.getLogger(__name__)
using_schemata = ["delivery_splitter"]


async def DeliverySplitter(config: dict, ready: Ready) -> None:
    async def rebuild_activities_and_run():
        async with (await storage.storage()).batched():
            await activities_rebuild()

        ready()
        logger.info("delivery_splitter: activities rebuilt, now tailing live")
        await activities_handle_events()

    await storage.init(config)
    await (await storage.storage()).ensure_schema()
    logger.info("delivery_splitter: schema ready, rebuilding follower history")
    async with (await storage.storage()).batched():
        await followers_rebuild()
    logger.info("delivery_splitter: follower history rebuilt, rebuilding activities")

    await asyncio.gather(followers_handle_events(), rebuild_activities_and_run())

