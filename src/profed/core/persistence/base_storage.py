# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio
import logging
from contextlib import AsyncExitStack, asynccontextmanager
from typing import Any, Callable, Optional
import asyncpg

from profed.core.persistence.db_connections import fetch_pool
from profed.core.persistence.unusable import unusable_data


logger = logging.getLogger(__name__)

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
        self._refused: list = []
        self._flushing = asyncio.Lock()

    @asynccontextmanager
    async def batched(self):
        self._batching += 1
        try:
            yield self
        finally:
            self._batching -= 1

            if self._batching == 0:
                await self.flush(self.skip)

    def skip(self, arguments: tuple, error: Exception) -> None:
        logger.error("skipping a row that cannot be stored: %.1000r", arguments, exc_info=error)

    def refuse(self, arguments: tuple, error: Exception) -> None:
        self._refused.append((arguments, error))

    def unusable_row(self) -> Callable[[tuple, Exception], None]:
        return self.skip if self._batching > 0 else self.refuse

    async def flush(self, unusable_row: Callable[[tuple, Exception], None]) -> None:
        async with self._flushing:
            pending, self._buffered = self._buffered, []

            if not pending:
                return

            async with self._pool.acquire() as conn:
                for sql, arguments in runs(pending):
                    await self.written(conn, sql, arguments, unusable_row)

    async def written(self, conn, sql: str, arguments: list, unusable_row: Callable[[tuple, Exception], None]) -> None:
        try:
            if len(arguments) == 1:
                await conn.execute(sql, *arguments[0])
            else:
                await conn.executemany(sql, arguments)
        except unusable_data() as error:
            if len(arguments) > 1:
                for one in arguments:
                    await self.written(conn, sql, [one], unusable_row)
            else:
                unusable_row(arguments[0], error)

    def raise_refused(self, arguments: tuple) -> None:
        error = next((error for refused, error in self._refused if refused is arguments), None)

        if error is not None:
            self._refused = [entry for entry in self._refused if entry[0] is not arguments]
            raise error

    async def execute(self, sql: str, *args: Any) -> None:
        self._buffered.append((sql, args))

        if self._batching == 0 or len(self._buffered) >= BATCH:
            await self.flush(self.unusable_row())

        self.raise_refused(args)

    async def write_row(self, sql: str, *args: Any) -> Optional[dict]:
        await self.flush(self.unusable_row())

        async with self._pool.acquire() as conn:
            row = await conn.fetchrow(sql, *args)

        return dict(row) if row is not None else None

    async def fetch_one(self, sql: str, *args: Any) -> Optional[dict]:
        return await self.write_row(sql, *args)

    async def expected_row(self, sql: str, *args: Any) -> dict:
        row = await self.fetch_one(sql, *args)
        if row is None:
            raise LookupError(f"no row for {sql}")

        return row

    async def fetch_all(self, sql: str, *args: Any) -> list[dict]:
        await self.flush(self.unusable_row())

        async with self._pool.acquire() as conn:
            rows = await conn.fetch(sql, *args)

        return [dict(row) for row in rows]

    async def stream(self, sql: str, *args: Any):
        await self.flush(self.unusable_row())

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
                            max_size=int(config["pool_max_size"]),
                            patience=float(config["connection_timeout"]))

