# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio
from asyncpg import Pool
from collections.abc import AsyncGenerator
from functools import partial

from profed.core import memory
from profed.core.persistence.db_connections import persistently
from .queries import Row, max_id
from .reader import reader
from .stream import Stream


async def head(pool: Pool, config: dict[str, str], topic: str) -> int:
    async with pool.acquire() as conn:
        return await max_id(conn, config["schema"], topic)


async def subscribe(pool: Pool,
                    config: dict[str, str],
                    topic: str,
                    last_seen: int = 0,
                    caught_up: asyncio.Event | None = None) -> AsyncGenerator[Row, None]:
    stream = Stream(pool, config, topic, int(last_seen))
    source = reader(pool, config, topic)
    subscription = await source.register(stream)
    patience = float(config["connection_timeout"])
    caught_up_once = False

    try:
        while True:
            if subscription.failure is not None:
                raise subscription.failure

            if subscription.behind:
                subscription.behind = False
                target = source.position

                while True:
                    page = await persistently(partial(stream.page, target), patience)

                    for row in page:
                        yield row
                    if page:
                        continue
                    if not stream.held:
                        break

                    await asyncio.sleep(stream.gap_timeout)

                if not caught_up_once:
                    caught_up_once = True
                    if caught_up is not None:
                        caught_up.set()
                    memory.release()
                continue

            try:
                row = await asyncio.wait_for(subscription.queue.get(),
                                             stream.gap_timeout if stream.watching() else None)
            except TimeoutError:
                row = None

            if row is not None and row[0] > stream.position:
                yield stream.accept(row)

            if stream.watching():
                await persistently(stream.audit, patience)
    finally:
        source.release(subscription)

