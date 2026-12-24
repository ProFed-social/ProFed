# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio

from profed.core.readiness import Ready

from . import storage
from .projections import handle_answers, handle_followers, rebuild_answers, rebuild_followers


using_schemata = ["accept_handler"]


async def AcceptHandler(config: dict, ready: Ready) -> None:
    await storage.init(config)
    await (await storage.storage()).ensure_schema()

    async with (await storage.storage()).batched():
        await rebuild_followers()
        await rebuild_answers()

    ready()
    await asyncio.gather(handle_followers(), handle_answers())

