# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio
import logging
from profed.core.readiness import Ready
from . import claims
from . import instance_key
from . import projection
from . import remote_actors
from . import person
from . import worker
from .guard import watch
from . import storage


logger = logging.getLogger(__name__)

using_schemata = ["me_links"]


async def MeLinks(config: dict, ready: Ready) -> None:
    worker.configure(config)

    await storage.init(config)
    await (await storage.storage()).ensure_schema()

    async def rebuild_state() -> None:
        await asyncio.gather(person.person_rebuild(), remote_actors.rebuild(), projection.rebuild(), claims.rebuild())

    async with (await storage.storage()).batched():
        await asyncio.gather(instance_key.rebuild(), rebuild_state())

    ready()
    logger.info("me_links: projections rebuilt, tailing")

    worker.workers().start()

    await asyncio.gather(instance_key.handle_events(),
                         projection.handle_events(),
                         claims.handle_events(),
                         person.person_handle_events(),
                         remote_actors.handle_events(),
                         watch(config))

