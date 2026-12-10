# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio
from profed.core.readiness import Ready
from .translator import handle_events


async def RemoteAccounts(config: dict, ready: Ready) -> None:
    asyncio.create_task(handle_events(), name="remote_accounts")
    ready()

