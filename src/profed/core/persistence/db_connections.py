# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import json
import asyncpg
from contextlib import asynccontextmanager
from contextvars import ContextVar
from typing import AsyncIterator


def _json_default(obj):
    if isinstance(obj, set):
        return sorted(obj)
    raise TypeError(f"Object of type {type(obj).__name__} is not JSON serializable")


def _dumps(obj) -> str:
    return json.dumps(obj, default=_json_default)


async def _init_connection(conn: asyncpg.Connection) -> None:
    await conn.set_type_codec("jsonb", encoder=_dumps, decoder=json.loads, schema="pg_catalog")


_pools: dict[str, asyncpg.Pool] = {}


async def fetch_pool(**kwargs) -> asyncpg.Pool:
    key = json.dumps(kwargs, sort_keys=True)
    if key not in _pools:
        _pools[key] = await asyncpg.create_pool(**kwargs, init=_init_connection)
    return _pools[key]


def create_held():
    h: ContextVar[dict] = ContextVar("held_connections", default={})

    def held_connection(pool: asyncpg.Pool):
        return h.get().get(pool)

    @asynccontextmanager
    async def held(pool: asyncpg.Pool) -> AsyncIterator[asyncpg.Connection]:
        already = held_connection(pool)

        if already is not None:
            yield already
            return

        async with pool.acquire() as conn:
            token = h.set({**h.get(), pool: conn})
            try:
                yield conn
            finally:
                h.reset(token)

    return held_connection, held


held_connection, held = create_held()
