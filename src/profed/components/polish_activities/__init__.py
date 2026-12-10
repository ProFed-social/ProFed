# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio
import logging
from profed.core.readiness import Ready
from . import storage
from .instance_key import handle_events as instance_key_handle_events, rebuild as instance_key_rebuild
from .person import person_handle_events, person_rebuild
from .remote_actors import handle_events as remote_actors_handle_events, rebuild as remote_actors_rebuild
from .translator import handle_events


logger = logging.getLogger(__name__)
using_schemata = ["polish_activities"]


async def PolishActivities(config: dict, ready: Ready) -> None:
    await storage.init(config)
    await (await storage.storage()).ensure_schema()
    async with (await storage.storage()).batched():
        await asyncio.gather(instance_key_rebuild(), person_rebuild(), remote_actors_rebuild())

    ready()
    logger.info("polish_activities: projections rebuilt, tailing")

    await asyncio.gather(person_handle_events(),
                         remote_actors_handle_events(),
                         instance_key_handle_events(),
                         handle_events())

