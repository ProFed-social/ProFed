# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from .storage import storage
from .worker import publish, submit_due


async def forget_orphans() -> int:
    async def forget(rows: list) -> int:
        for row in rows:
            await (await storage()).forget_verification(row["actor_url"], row["link_url"])
            await publish("deleted", row["actor_url"], row["link_url"], {})

        return len(rows)

    return await forget(await (await storage()).orphaned())


async def sweep() -> int:
    return await forget_orphans() + await submit_due()

