# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio

from profed.core.readiness import Ready

from . import storage
from .translator import handle_followers_events, handle_organization_events, handle_statuses_events


using_schemata = ["organization_account"]


async def OrganizationAccount(config: dict, ready: Ready) -> None:
    await storage.init(config)
    await (await storage.storage()).ensure_schema()
    ready()

    await asyncio.gather(handle_organization_events(), handle_followers_events(), handle_statuses_events())

