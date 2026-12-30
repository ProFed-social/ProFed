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
    for pages in (home,
                  conversations,
                  bookmarks,
                  compose,
                  statuses,
                  profile,
                  profile_editor,
                  auth,
                  sign_in_as,
                  identities,
                  organizations,
                  organization_editor,
                  organization_management,
                  settings,
                  files):
        app.include_router(pages.router, include_in_schema=False)
    _mounted.set()

