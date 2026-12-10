# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from contextlib import AsyncExitStack, asynccontextmanager
from typing import Any, Optional
import asyncpg

from profed.core.persistence.db_connections import fetch_pool


BATCH = 500


@asynccontextmanager
async def batching(*storages):
    async with AsyncExitStack() as stack:
        for store in storages:
            await stack.enter_async_context(store.batched())

        yield storages


def runs(buffered: list) -> list:
    grouped: list = []

    for sql, arguments in buffered:
        if grouped and grouped[-1][0] == sql:
            grouped[-1][1].append(arguments)
        else:
            grouped.append((sql, [arguments]))

    return grouped


class BaseStorage:
    def __init__(self, pool: asyncpg.Pool):
        self._pool = pool
        self._buffered: list = []
        self._batching = 0

    @asynccontextmanager
    async def batched(self):
        self._batching += 1
        try:
            yield self
        finally:
            self._batching -= 1

            if self._batching == 0:
                await self.flush()

    async def flush(self) -> None:
        pending, self._buffered = self._buffered, []

        if not pending:
            return

        async with self._pool.acquire() as conn:
            for sql, arguments in runs(pending):
                if len(arguments) == 1:
                    await conn.execute(sql, *arguments[0])
                else:
                    await conn.executemany(sql, arguments)

    async def execute(self, sql: str, *args: Any) -> None:
        if self._batching == 0:
            async with self._pool.acquire() as conn:
                await conn.execute(sql, *args)
            return

        self._buffered.append((sql, args))

        if len(self._buffered) >= BATCH:
            await self.flush()

    async def write_row(self, sql: str, *args: Any) -> Optional[dict]:
        await self.flush()

        async with self._pool.acquire() as conn:
            row = await conn.fetchrow(sql, *args)

        return dict(row) if row is not None else None

    async def fetch_one(self, sql: str, *args: Any) -> Optional[dict]:
        return await self.write_row(sql, *args)

    async def fetch_all(self, sql: str, *args: Any) -> list[dict]:
        await self.flush()

        async with self._pool.acquire() as conn:
            rows = await conn.fetch(sql, *args)

        return [dict(row) for row in rows]

    async def stream(self, sql: str, *args: Any):
        await self.flush()

        async with self._pool.acquire() as conn:
            async with conn.transaction():
                async for row in conn.cursor(sql, *args):
                    yield dict(row)


async def init_pool(config: dict) -> asyncpg.Pool:
    return await fetch_pool(host=config["host"],
                            port=int(config["port"]),
                            database=config["database"],
                            user=config["user"],
                            password=config["password"],
                            min_size=int(config["pool_min_size"]),
                            max_size=int(config["pool_max_size"]))

