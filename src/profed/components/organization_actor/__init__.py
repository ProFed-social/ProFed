# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from profed.core.media_storage import init_media_storage
from profed.core.readiness import Ready

from . import storage
from .translator import handle_events, rebuild


using_schemata = ["organization_actor"]


async def OrganizationActor(config: dict, ready: Ready) -> None:
    await init_media_storage()
    await storage.init(config)

    async with (await storage.storage()).batched():
        await rebuild()

    ready()
    await handle_events()

