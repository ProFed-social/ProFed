# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio
from profed.core.readiness import Ready
from . import storage
from .projections import queue_handle_events, queue_rebuild, keys_handle_events, keys_rebuild
from . import sender


using_schemata = ["delivery_distributor"]


async def DeliveryDistributor(config: dict, ready: Ready) -> None:
    await storage.init(config)
    await (await storage.storage()).ensure_schema()
    async with (await storage.storage()).batched():
        await asyncio.gather(queue_rebuild(), keys_rebuild())

    ready()
    sender.start(config, await (await storage.storage()).recipients_with_work())

    await asyncio.gather(keys_handle_events(), queue_handle_events())

