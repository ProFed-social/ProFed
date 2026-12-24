# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from contextlib import asynccontextmanager
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, Mock

import pytest

import profed.components.delivery_distributor as distributor
from profed.components.delivery_distributor import instance_key, organization_keys, projections, sender, servers
from profed.components.delivery_distributor import storage as storage_module
from profed.federation import server_software


def at():
    return datetime(2026, 12, 21, tzinfo=timezone.utc)


def checked(software):
    return {"checked_at": at().isoformat(), "stable_since": at().isoformat(), "software": software}


async def test_the_distributor_learns_what_software_each_server_runs(fake_bus, monkeypatch):
    conn = MagicMock(execute=AsyncMock())
    pool = MagicMock(acquire=MagicMock(return_value=MagicMock(__aenter__=AsyncMock(return_value=conn),
                                                              __aexit__=AsyncMock(return_value=False))))
    monkeypatch.setattr(server_software, "init_pool", AsyncMock(return_value=pool))
    fake_bus.topic("known_servers").messages = [(1, "discovered", "pro.example", at(), {}),
                                                (2, "updated", "pro.example", at(), checked("profed")),
                                                (3, "lost", "gone.example", at(), {})]

    await servers.init({})
    await servers.rebuild()

    assert [(" ".join(call.args[0].split()[:3]), call.args[1:]) for call in conn.execute.await_args_list] == [
        ("CREATE UNLOGGED TABLE", ()),
        ("INSERT INTO delivery_distributor.server_software", ("pro.example", "profed")),
        ("DELETE FROM delivery_distributor.server_software", ("gone.example",))]


@pytest.fixture
def started(monkeypatch):
    calls = []

    def noted(name, value=None):
        async def call(*args, **kwargs):
            calls.append(name)
            return value
        return call

    @asynccontextmanager
    async def batched():
        yield

    store = Mock(ensure_schema=AsyncMock(), batched=batched, recipients_with_work=AsyncMock(return_value=[]))
    monkeypatch.setattr(storage_module, "init", noted("storage.init"))
    monkeypatch.setattr(storage_module, "storage", AsyncMock(return_value=store))
    for module, name in ((projections, "queue_rebuild"),
                         (projections, "keys_rebuild"),
                         (organization_keys, "rebuild"),
                         (projections, "keys_handle_events"),
                         (organization_keys, "handle_events"),
                         (instance_key, "rebuild"),
                         (instance_key, "handle_events"),
                         (projections, "queue_handle_events")):
        monkeypatch.setattr(distributor if module is projections else module,
                            name,
                            noted(f"instance_key.{name}" if module is instance_key else name))
    monkeypatch.setattr(servers, "init", noted("servers.init"))
    monkeypatch.setattr(servers, "rebuild", noted("servers.rebuild"))
    monkeypatch.setattr(servers, "handle_events", noted("servers.handle_events"))
    monkeypatch.setattr(sender, "start", Mock(side_effect=lambda *args: calls.append("sender.start")))
    return calls


async def test_the_distributor_knows_the_servers_before_it_sends(started):
    await distributor.DeliveryDistributor({}, lambda: started.append("ready"))

    assert started.index("servers.init") < started.index("servers.rebuild") < started.index("ready")
    assert started.index("sender.start") < started.index("servers.handle_events")


async def test_the_distributor_can_sign_before_it_sends(started):
    await distributor.DeliveryDistributor({}, lambda: started.append("ready"))

    assert started.index("instance_key.rebuild") < started.index("ready") < started.index("instance_key.handle_events")

