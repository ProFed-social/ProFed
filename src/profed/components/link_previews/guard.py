# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio
import logging
from datetime import datetime, timezone
from profed.core.workers import jittered_sleep
from .config import cfg
from .storage import storage
from .worker import publish, workers


logger = logging.getLogger(__name__)


async def submit_unchecked() -> int:
    return len([workers().submit(row["link_url"], row["link_url"]) for row in await (await storage()).unchecked()])


async def visit_due(now: datetime) -> int:
    async def visit(row):
        if row["still_linked"]:
            workers().submit(row["link_url"], row["link_url"])
        else:
            await publish("deleted", row["link_url"], {})

    async def visit_all(rows):
        for row in rows:
            await visit(row)

        return len(rows)

    return await visit_all(await (await storage()).due(now))


async def sweep() -> int:
    return await submit_unchecked() + await visit_due(datetime.now(timezone.utc))


async def watch(sleep=jittered_sleep) -> None:
    while True:
        try:
            logger.info("link_previews: %d links submitted", await sweep())
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("link_previews: sweep failed")

        await sleep(float(cfg["sweep_interval"]))

