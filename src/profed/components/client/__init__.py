# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio

from profed.core.key_value_store import init_key_value_store
from profed.core.readiness import Ready

from . import api_client, auth, bookmarks, compose, conversations, errors, files, home, identities
from . import organization_editor, organization_management, organizations, profile, profile_editor, settings
from . import sign_in_as, statuses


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
    app.include_router(profile_editor.router)
    app.include_router(auth.router)
    app.include_router(sign_in_as.router)
    app.include_router(identities.router)
    app.include_router(organizations.router)
    app.include_router(organization_editor.router)
    app.include_router(organization_management.router)
    app.include_router(settings.router)
    app.include_router(files.router)
    _mounted.set()

