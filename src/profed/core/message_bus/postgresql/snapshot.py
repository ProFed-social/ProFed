# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from contextlib import asynccontextmanager
from typing import Any

from asyncpg import Connection, Pool
from asyncpg.pool import PoolConnectionProxy


def snapshots_on(conn: Connection | PoolConnectionProxy, schema: str, topic: str):
    async def publish(snapshot: dict[str, Any], last_event_id: int) -> None:
        await conn.execute(f"""
            INSERT INTO
                {schema}.{topic}_snapshots (payload, last_event_id)
            VALUES
                ($1, $2)""",
                           snapshot,
                           last_event_id)

    return publish


@asynccontextmanager
async def publishing_snapshots(pool: Pool, schema: str, topic: str):
    async with pool.acquire() as conn:
        async with conn.transaction():
            yield snapshots_on(conn, schema, topic)

        await conn.execute(f"NOTIFY {schema}_{topic}_snapshot")


async def last_snapshot(pool: Pool, schema: str, topic: str):
    async with pool.acquire() as conn:
        row = await conn.fetchrow(f"""
            SELECT
                last_event_id,
                payload
            FROM
                {schema}.{topic}_snapshots
            ORDER BY
                last_event_id DESC
            LIMIT 1""")

    return (row["last_event_id"], row["payload"]) if row else (0, [])


async def last_snapshot_id(pool: Pool, schema: str, topic: str) -> int:
    async with pool.acquire() as conn:
        return await conn.fetchval(f"""
            SELECT
                MAX(last_event_id) AS last_event_id
            FROM
                {schema}.{topic}_snapshots""") or 0

