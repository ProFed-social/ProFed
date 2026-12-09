# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from profed.core.workers import jittered_sleep
from .config import cfg
from .storage import storage
from .worker import publish, workers


logger = logging.getLogger(__name__)


async def forget_orphans() -> int:
    async def forget(rows):
        for row in rows:
            await publish("deleted", row["link_url"], {})

        return len(rows)

    return await forget(await (await storage()).orphaned())


async def submit_due(now: datetime) -> int:
    return len([workers().submit(row["link_url"], row["link_url"])
                for row in await (await storage()).due(now, timedelta(seconds=cfg["lease"]))])


async def sweep() -> int:
    return await forget_orphans() + await submit_due(datetime.now(timezone.utc))


async def watch(sleep=jittered_sleep) -> None:
    while True:
        try:
            logger.info("link_previews: %d links submitted", await sweep())
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("link_previews: sweep failed")

        await sleep(float(cfg["sweep_interval"]))

