# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from profed.core.workers import jittered_sleep
from .storage import storage
from .worker import workers


logger = logging.getLogger(__name__)


async def submit_due(config: dict, now: datetime) -> int:
    return len([workers().submit(row["object_url"], row["object_url"])
                for row in await (await storage()).due(now, timedelta(seconds=float(config["lease"])))])


async def sweep(config: dict) -> int:
    return await submit_due(config, datetime.now(timezone.utc))


async def watch(config: dict, sleep=jittered_sleep) -> None:
    while True:
        try:
            logger.info("reaction_collections: %d collections submitted", await sweep(config))
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("reaction_collections: sweep failed")

        await sleep(float(config["sweep_interval"]))

