# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio
from profed.core.readiness import Ready
from . import fetcher
from . import instance_key
from . import resolution
from . import storage
from .translator import handle_events


using_schemata = ["activity_resolver"]


async def ActivityResolver(config: dict, ready: Ready) -> None:
    await storage.init(config)
    await (await storage.storage()).ensure_schema()
    async with (await storage.storage()).batched():
        await asyncio.gather(resolution.rebuild(), instance_key.rebuild())

    ready()

    fetcher.start(config)

    await asyncio.gather(instance_key.handle_events(), resolution.handle_events(), handle_events())

