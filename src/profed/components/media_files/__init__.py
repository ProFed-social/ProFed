# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from profed.core.media_storage import init_media_storage
from profed.core.readiness import Ready

from .removal import handle_events


async def MediaFiles(config: dict, ready: Ready) -> None:
    await init_media_storage()
    ready()
    await handle_events()

