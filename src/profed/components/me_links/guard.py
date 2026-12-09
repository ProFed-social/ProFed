# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from profed.core.workers import jittered_sleep
from .storage import storage
from .worker import publish, workers


logger = logging.getLogger(__name__)


async def forget_orphans() -> int:
    async def forget(rows):
        for row in rows:
            await (await storage()).forget_verification(row["actor_url"], row["link_url"])
            await publish("deleted", row["actor_url"], row["link_url"], {})

        return len(rows)

    return await forget(await (await storage()).orphaned())


async def submit_due(config: dict, now: datetime) -> int:
    return len([workers().submit((row["actor_url"], row["link_url"]), row["profile_url"])
                for row in await (await storage()).due(now, timedelta(seconds=float(config.get("lease", 300))))])


async def sweep(config: dict) -> int:
    return await forget_orphans() + await submit_due(config, datetime.now(timezone.utc))


async def watch(config: dict, sleep=jittered_sleep) -> None:
    while True:
        try:
            logger.info("me_links: %d links submitted", await sweep(config))
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("me_links: sweep failed")

        await sleep(float(config.get("sweep_interval", 3600)))

