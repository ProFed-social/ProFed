# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from unittest.mock import MagicMock

from profed.components import api
from profed.core.readiness import NotReady


async def test_api_does_not_require_proxy_token(monkeypatch):
    inited = []

    async def _fake_init(config, deactivate):
        inited.append(deactivate)
        return []

    monkeypatch.setattr(api.s2s, "init", _fake_init)
    monkeypatch.setattr(api.c2s, "init", _fake_init)
    reported = []
    await api.Api({}, lambda: reported.append("ready"))
    assert len(inited) == 2
    assert reported == ["ready"]


async def test_mount_endpoints_mounts_both(monkeypatch):
    mounted = []

    def _fake_mount(app, deactivate):
        mounted.append(app)

    monkeypatch.setattr(api.s2s, "mount_routers", _fake_mount)
    monkeypatch.setattr(api.c2s, "mount_routers", _fake_mount)
    app = MagicMock()
    await api.mount_endpoints(app, {})
    assert mounted == [app, app]


async def test_mount_endpoints_respects_deactivate(monkeypatch):
    mounted = []

    monkeypatch.setattr(api.s2s,
                        "mount_routers",
                        lambda app, deactivate: mounted.append("s2s"))
    monkeypatch.setattr(api.c2s,
                        "mount_routers",
                        lambda app, deactivate: mounted.append("c2s"))
    await api.mount_endpoints(MagicMock(), {"deactivate_routers": "s2s"})
    assert mounted == ["c2s"]


async def test_mount_endpoints_teaches_the_app_about_unready_storages(monkeypatch):
    monkeypatch.setattr(api.s2s, "mount_routers", lambda app, deactivate: None)
    monkeypatch.setattr(api.c2s, "mount_routers", lambda app, deactivate: None)
    app = MagicMock()

    await api.mount_endpoints(app, {})

    assert [call.args[0] for call in app.add_exception_handler.call_args_list] == [NotReady]

