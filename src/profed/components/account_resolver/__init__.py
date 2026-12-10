# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio
import logging
from profed.core.readiness import Ready
from . import gate
from . import instance_key
from . import projection
from . import unknown_actors
from . import worker
from . import storage


logger = logging.getLogger(__name__)
using_schemata = ["account_resolver"]


async def AccountResolver(config: dict, ready: Ready) -> None:
    worker.configure(config)
    gate.init(config)

    await storage.init(config)
    await (await storage.storage()).ensure_schema()
    async with (await storage.storage()).batched():
        await asyncio.gather(instance_key.rebuild(), projection.rebuild())

    ready()

    unknown_actors.workers().start()
    logger.info("account_resolver: %d unfinished processes resumed", await unknown_actors.resume())

    await asyncio.gather(instance_key.handle_events(), projection.handle_events(), unknown_actors.handle_events())

