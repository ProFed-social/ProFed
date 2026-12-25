# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio
from typing import List
from profed.core.key_value_store import init_key_value_store
from . import projection, provider, router


async def init_tokens() -> asyncio.Task:
    await projection.tokens_rebuild()
    return asyncio.create_task(projection.tokens_handle_events(), name="c2s_oauth_tokens")


async def init(config: dict) -> List[asyncio.Task]:
    await init_key_value_store()
    await projection.apps_rebuild()
    await projection.codes_rebuild()
    await provider.rebuild()
    router.init(config)
    return [asyncio.create_task(projection.apps_handle_events(), name="c2s_oauth_apps"),
            asyncio.create_task(projection.codes_handle_events(), name="c2s_oauth_codes"),
            asyncio.create_task(provider.handle_events(), name="c2s_oauth_provider")]


def mount_routers(parent, deactivate: List[str]) -> None:
    parent.include_router(router.router)

