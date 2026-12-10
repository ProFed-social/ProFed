# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from profed.core.media_storage import init_media_storage
from profed.core.readiness import Ready
from .translator import handle_user_events, rebuild
from . import storage


using_schemata = ["user_person"]


async def UserPerson(config, ready: Ready):
    await init_media_storage()
    await storage.init(config)

    async with (await storage.storage()).batched():
        await rebuild()

    ready()
    await handle_user_events()

