# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from profed.core.persistence.base_storage import init_pool


async def reset_schemata(schemata, config):
    if not schemata:
        return

    async with (await init_pool(config)).acquire() as conn:
        for schema in schemata:
            await conn.execute(f"DROP SCHEMA IF EXISTS {schema} CASCADE")
            await conn.execute(f"CREATE SCHEMA {schema}")

