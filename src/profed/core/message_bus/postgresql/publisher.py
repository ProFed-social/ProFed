# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from contextlib import asynccontextmanager
from typing import Any

from asyncpg import Connection, Pool
from asyncpg.pool import PoolConnectionProxy


def publishing_on(conn: Connection | PoolConnectionProxy, schema: str, topic: str):
    async def publish(event_type: str,
                      object_id: str,
                      payload: dict[str, Any] | None = None,
                      message_id=None) -> int | None:
        return await conn.fetchval(f"""
            INSERT INTO
                {schema}.{topic} (event_type, object_id, payload, message_id)
            VALUES
                ($1, $2, $3, $4)
            ON CONFLICT (message_id) DO NOTHING
            RETURNING
                id""",
                                   event_type,
                                   object_id,
                                   payload if payload is not None else {},
                                   message_id)

    return publish


@asynccontextmanager
async def publishing(pool: Pool, schema: str, topic: str):
    async with pool.acquire() as conn:
        async with conn.transaction():
            yield publishing_on(conn, schema, topic)

        await conn.execute(f"NOTIFY {schema}_{topic}")

