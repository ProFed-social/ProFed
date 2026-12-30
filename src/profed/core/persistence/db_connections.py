# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio
from collections import defaultdict
from collections.abc import Awaitable, Callable
import json
import logging
from time import monotonic

import asyncpg

from profed.core.readiness import NotReady


logger = logging.getLogger(__name__)


class DatabaseUnavailable(NotReady):
    pass


def lost_connection() -> tuple[type[Exception], ...]:
    return (OSError,
            asyncpg.PostgresConnectionError,
            asyncpg.TooManyConnectionsError,
            asyncpg.CannotConnectNowError,
            asyncpg.AdminShutdownError,
            asyncpg.CrashShutdownError)


def pause() -> float:
    return 0.25


def patiently(patience: float) -> Callable:
    async def connected(*arguments, **settings) -> asyncpg.Connection:
        reason = None

        async def first_success() -> asyncpg.Connection:
            nonlocal reason

            while True:
                try:
                    return await asyncpg.connect(*arguments, **settings)
                except lost_connection() as error:
                    if reason is None:
                        logger.warning("no connection to the database, waiting up to %s s: %r", patience, error)
                    reason = error

                await asyncio.sleep(pause())

        try:
            return await asyncio.wait_for(first_success(), patience)
        except TimeoutError:
            raise DatabaseUnavailable(f"no connection to the database within {patience} s") from reason

    return connected


async def persistently(read: Callable[[], Awaitable], patience: float):
    given_up = monotonic() + patience

    while True:
        try:
            return await read()
        except (*lost_connection(), asyncpg.InterfaceError, asyncpg.InternalClientError) as error:
            if monotonic() >= given_up:
                raise
            logger.warning("lost the connection to the database, reading again: %r", error)

        await asyncio.sleep(pause())


def _json_default(obj):
    if isinstance(obj, set):
        return sorted(obj)
    raise TypeError(f"Object of type {type(obj).__name__} is not JSON serializable")


def _dumps(obj) -> str:
    return json.dumps(obj, default=_json_default)


async def _init_connection(conn: asyncpg.Connection) -> None:
    await conn.set_type_codec("jsonb", encoder=_dumps, decoder=json.loads, schema="pg_catalog")


_pools: dict[str, asyncpg.Pool] = {}
opening: defaultdict[str, asyncio.Lock] = defaultdict(asyncio.Lock)


async def fetch_pool(*, patience: float, **settings) -> asyncpg.Pool:
    key = json.dumps({"patience": patience, **settings}, sort_keys=True)
    async with opening[key]:
        if key not in _pools:
            _pools[key] = await asyncpg.create_pool(**settings, connect=patiently(patience), init=_init_connection)

    return _pools[key]

