# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from typing import Any, Optional
import asyncpg

from profed.core.persistence.db_connections import fetch_pool


class BaseStorage:
    def __init__(self,
                 pool: asyncpg.Pool):
        self._pool = pool

    async def execute(self, sql: str, *args: Any) -> None:
        async with self._pool.acquire() as conn:
            await conn.execute(sql, *args)

    async def write_row(self, sql: str, *args: Any) -> Optional[dict]:
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow(sql, *args)

        return dict(row) if row is not None else None

    async def fetch_one(self, sql: str, *args: Any) -> Optional[dict]:
        return await self.write_row(sql, *args)

    async def fetch_all(self, sql: str, *args: Any) -> list[dict]:
        async with self._pool.acquire() as conn:
            rows = await conn.fetch(sql, *args)

        return [dict(row) for row in rows]

    async def stream(self, sql: str, *args: Any):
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

