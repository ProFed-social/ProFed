# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio
from fastapi import FastAPI
from starlette.routing import Match
from unittest.mock import AsyncMock, patch
from profed.components import client as client_component
from profed.components.client import Client, mount_endpoints, api_client
from profed.components.client.errors import ClientError
from profed.core.component_manager import Component, collect_component_hooks


def _serves(app, path):
    scope = {"type": "http", "method": "GET", "path": path}
    return any(route.matches(scope)[0] == Match.FULL for route in app.routes)


async def test_the_entry_reports_ready_once_the_endpoints_are_mounted():
    client_component._mounted.clear()
    reported = []
    entry = asyncio.create_task(Client({}, lambda: reported.append("ready")))

    await asyncio.sleep(0)
    assert reported == []

    with patch("profed.components.client.init_key_value_store", AsyncMock()):
        await mount_endpoints(FastAPI(), {})

    await entry
    assert reported == ["ready"]


async def test_mount_endpoints_binds_the_api_client_and_mounts_the_profile_route():
    api_client._reset_api_client()
    app = FastAPI()

    with patch("profed.components.client.init_key_value_store", AsyncMock()):
        await mount_endpoints(app, {})

    assert api_client._app is app
    assert _serves(app, "/@alice")
    assert _serves(app, "/login")
    assert _serves(app, "/")
    assert _serves(app, "/files")
    api_client._reset_api_client()


def test_component_resolves_the_entry_without_db_schema():
    component = Component("client")
    assert component.entry is Client
    assert component.using_schemata == []


def test_mount_endpoints_is_collected_as_a_hook():
    hooks = collect_component_hooks(["client"], "mount_endpoints")
    assert hooks["client"] is mount_endpoints


async def test_mount_endpoints_installs_the_client_error_page():
    api_client._reset_api_client()
    app = FastAPI()

    with patch("profed.components.client.init_key_value_store", AsyncMock()):
        await mount_endpoints(app, {})

    assert ClientError in app.exception_handlers

