# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from profed.core.readiness import Ready
from .handler import handle_incoming_activities


async def FollowHandler(config: dict, ready: Ready) -> None:
    ready()
    await handle_incoming_activities()

