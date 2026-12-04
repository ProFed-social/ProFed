# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio
import logging
from . import objects, storage


logger = logging.getLogger(__name__)

using_schemata = ["link_previews"]


async def LinkPreviews(config: dict) -> None:
    await storage.init(config)
    store = await storage.storage()
    await store.ensure_schema()

    await asyncio.gather(objects.own_rebuild(), objects.incoming_rebuild())
    store.rebuild_finished()
    logger.info("link_previews: object links rebuilt, tailing")

    await asyncio.gather(objects.own_handle_events(), objects.incoming_handle_events())

