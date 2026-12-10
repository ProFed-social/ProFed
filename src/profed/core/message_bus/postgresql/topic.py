
# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from typing import Dict, Any, AsyncGenerator, Tuple
import asyncio
from asyncpg import Pool
from .publisher import Publisher
from .snapshot import SnapshotPublisher, last_snapshot, last_snapshot_id
from .subscriber import head, subscribe
from profed.core.persistence.db_connections import held

class Topic:
    def __init__(self, pool: Pool, config: Dict[str, str], name: str):
        self._pool = pool
        self._config = config
        self._name = name

    def publish(self) -> Publisher:
        return Publisher(self._pool, self._config["schema"], self._name)

    def publish_snapshot(self) -> SnapshotPublisher:
        return SnapshotPublisher(self._pool, self._config["schema"], self._name)

    def subscribe(self, last_seen: int = 0, caught_up: asyncio.Event | None = None) \
            -> AsyncGenerator[Tuple[int, str, str, Any, Dict[str, Any]], None]:
        return subscribe(self._pool, self._config, self._name, last_seen, caught_up)

    def head(self):
        return head(self._pool, self._config, self._name)

    def last_snapshot(self):
        return last_snapshot(self._pool, self._config["schema"], self._name)

    def last_snapshot_id(self):
        return last_snapshot_id(self._pool, self._config["schema"], self._name)


class MessageIdLookupTopic(Topic):
    async def exists(self, message_id) -> bool:
        async with held(self._pool) as conn:
            return await conn.fetchval(f"""SELECT EXISTS
                                               (SELECT 1
                                                FROM {self._config['schema']}.{self._name}
                                                WHERE message_id = $1)""",
                                       message_id)

