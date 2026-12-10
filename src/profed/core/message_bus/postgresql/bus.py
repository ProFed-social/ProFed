# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from typing import Dict
import asyncpg

from .topic import Topic, MessageIdLookupTopic
from profed.core.persistence.db_connections import held


class MessageBus:
    def __init__(self, config: Dict[str, str], pool: asyncpg.Pool):
        self._config = config
        self._pool = pool

    def topic(self, name: str, lookup_message_ids: bool = False):
        return (MessageIdLookupTopic
                if lookup_message_ids
                else Topic)(self._pool, self._config, name)

    async def health_check(self):
        async with held(self._pool) as conn:
            await conn.fetchval("SELECT 1")

