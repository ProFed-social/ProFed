# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio
import logging
from profed.core.readiness import Ready
from . import projection
from . import resolution
from . import worker
from .guard import watch
from . import storage


logger = logging.getLogger(__name__)

using_schemata = ["reaction_collections"]


async def ReactionCollections(config: dict, ready: Ready) -> None:
    worker.configure(config)

    await storage.init(config)
    await (await storage.storage()).ensure_schema()
    async with (await storage.storage()).batched():
        await asyncio.gather(projection.rebuild(), resolution.rebuild())

    ready()
    logger.info("reaction_collections: projection rebuilt, tailing")

    worker.workers().start()

    await asyncio.gather(projection.handle_events(), resolution.handle_events(), watch(config))

