# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio
from collections.abc import Awaitable, Callable

from fastapi import HTTPException

from profed.components.api.config import cfg


def visibility_poll() -> float:
    return 0.01


async def until_visible(readable: Callable[[], Awaitable[bool]]) -> None:
    async def seen() -> None:
        while not await readable():
            await asyncio.sleep(visibility_poll())

    try:
        await asyncio.wait_for(seen(), cfg["media_visible_timeout"])
    except TimeoutError:
        raise HTTPException(status_code=503, detail="attachment_not_ready")

