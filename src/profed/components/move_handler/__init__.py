# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio

from profed.core.readiness import Ready

from . import storage
from .projections import (handle_actors,
                          handle_followers,
                          handle_moves,
                          rebuild_actors,
                          rebuild_followers,
                          rebuild_moves)


using_schemata = ["move_handler"]


async def MoveHandler(config: dict, ready: Ready) -> None:
    await storage.init(config)
    await (await storage.storage()).ensure_schema()

    async with (await storage.storage()).batched():
        await rebuild_followers()
        await rebuild_actors()
        await rebuild_moves()

    ready()
    await asyncio.gather(handle_followers(), handle_actors(), handle_moves())

