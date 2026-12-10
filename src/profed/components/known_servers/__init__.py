# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio
import logging
from profed.core.readiness import Ready
from . import claims
from . import projection
from . import worker
from .guard import watch
from .storage import init as init_storage, storage as _storage


logger = logging.getLogger(__name__)

using_schemata = ["known_servers"]


async def KnownServers(config: dict, ready: Ready) -> None:
    worker.configure(config)

    await init_storage(config)
    await (await _storage()).ensure_schema()
    await asyncio.gather(projection.rebuild(), claims.rebuild())
    ready()
    logger.info("known_servers: projections rebuilt, tailing")

    worker.workers().start()

    await asyncio.gather(projection.handle_events(), claims.handle_events(), watch(config))

