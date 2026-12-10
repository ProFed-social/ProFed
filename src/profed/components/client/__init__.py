# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio
from profed.core.key_value_store import init_key_value_store
from profed.core.readiness import Ready
from . import api_client, errors, profile, auth, settings, home, compose, conversations, statuses, bookmarks


_mounted = asyncio.Event()


async def Client(config, ready: Ready):
    await _mounted.wait()
    ready()


async def mount_endpoints(app, config):
    await init_key_value_store()
    api_client.bind(app)
    errors.mount(app)
    app.include_router(home.router)
    app.include_router(conversations.router)
    app.include_router(bookmarks.router)
    app.include_router(compose.router)
    app.include_router(statuses.router)
    app.include_router(profile.router)
    app.include_router(auth.router)
    app.include_router(settings.router)
    app.include_router(bookmarks.router)
    _mounted.set()

