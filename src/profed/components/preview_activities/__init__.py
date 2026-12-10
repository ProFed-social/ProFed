# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio

from profed.core.readiness import Ready
from . import media_projection, storage
from .config import parse
from .translator import handle_events, workers


using_schemata = ["preview_activities"]


async def PreviewActivities(config: dict, ready: Ready) -> None:
    await storage.init(config)

    async with (await storage.storage()).batched():
        await media_projection.rebuild()

    ready()
    workers().start()
    await asyncio.gather(media_projection.handle_events(), handle_events())

