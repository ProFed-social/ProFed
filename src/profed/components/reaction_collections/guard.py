# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio
import logging
from datetime import datetime, timezone
from profed.core.message_bus import message_bus
from profed.core.workers import jittered_sleep
from profed.topics.reactions_resolution_topic import claim_id
from . import worker
from .storage import storage


logger = logging.getLogger(__name__)


async def claim(object_url: str, collection_url: str, cycle: int, attempt: int) -> bool:
    async with message_bus().topic("reactions_resolution").publish() as publish:
        return await publish(event_type="attempting",
                             object_id=object_url,
                             payload={"object_url": object_url,
                                      "collection_url": collection_url,
                                      "cycle": cycle,
                                      "attempt": attempt},
                             message_id=claim_id(object_url, cycle, attempt)) is not None


def next_round(state: str, cycle: int, attempt: int) -> tuple:
    return ((cycle, attempt + 1)
            if state in ("attempting", "failed") else
            (cycle + 1, 0)
            if state else
            (0, 0))


async def submit_due(config: dict, now: datetime) -> int:
    async def taken(row: dict, cycle: int, attempt: int) -> bool:
        if not await claim(row["object_url"], row["collection_url"], cycle, attempt):
            return False

        await worker.enqueue(row["object_url"], row["collection_url"], cycle, attempt)

        return True

    return len([row
                for row in await (await storage()).due(now, config["lease"])
                if await taken(row, *next_round(row["state"], row["cycle"], row["attempt"]))])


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

