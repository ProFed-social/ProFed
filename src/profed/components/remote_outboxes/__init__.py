# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio
import logging

from profed.core.readiness import Ready
from profed.federation.rounds import watch

from . import claims, instance_key, projections, storage, worker


logger = logging.getLogger(__name__)

using_schemata = ["remote_outboxes"]


async def RemoteOutboxes(config: dict, ready: Ready) -> None:
    await storage.init(config)
    await (await storage.storage()).ensure_schema(config["min_wait"])

    async with (await storage.storage()).batched():
        await asyncio.gather(projections.rebuild_followers(),
                             projections.rebuild_remote_actors(),
                             projections.rebuild_arrivals(),
                             projections.rebuild_people(),
                             projections.rebuild_organizations(),
                             claims.rebuild(),
                             instance_key.rebuild())

    ready()
    logger.info("remote_outboxes: projections rebuilt, tailing")

    worker.workers.start()

    await asyncio.gather(projections.handle_followers(),
                         projections.handle_remote_actors(),
                         projections.handle_arrivals(),
                         projections.handle_people(),
                         projections.handle_organizations(),
                         claims.handle_events(),
                         instance_key.handle_events(),
                         watch("remote_outboxes", worker.sweep, config))

