# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, Mock

import pytest

from profed import __main__ as main
from profed.components import organization_account, organization_actor
from profed.core.component_manager import Component


@pytest.mark.parametrize("name", ["organization_actor", "organization_activities", "organization_account"])
def test_an_organization_component_starts_by_default(name):
    assert name in main.standard_components()


@pytest.mark.parametrize("name, schemata", [("organization_actor", ["organization_actor"]),
                                            ("organization_activities", []),
                                            ("organization_account", ["organization_account"])])
def test_an_organization_component_has_an_entry_and_owns_its_schema(name, schemata):
    component = Component(name)

    assert (component.entry is not None, component.using_schemata) == (True, schemata)


def recorder(log):
    @asynccontextmanager
    async def batched():
        log.append("batch")
        yield
        log.append("flushed")

    return Mock(batched=batched, ensure_schema=AsyncMock(side_effect=lambda: log.append("schema")))


async def test_the_organization_actor_rebuilds_before_it_is_ready(monkeypatch):
    log = []
    store = recorder(log)
    monkeypatch.setattr(organization_actor.storage, "init", AsyncMock())
    monkeypatch.setattr(organization_actor.storage, "storage", AsyncMock(return_value=store))
    monkeypatch.setattr(organization_actor, "rebuild", AsyncMock(side_effect=lambda: log.append("rebuild")))
    monkeypatch.setattr(organization_actor, "handle_events", AsyncMock(side_effect=lambda: log.append("events")))

    await organization_actor.OrganizationActor({}, lambda: log.append("ready"))

    assert log == ["batch", "rebuild", "flushed", "ready", "events"]


async def test_the_organization_account_creates_its_tables_before_it_is_ready(monkeypatch):
    log = []
    monkeypatch.setattr(organization_account.storage, "init", AsyncMock())
    monkeypatch.setattr(organization_account.storage, "storage", AsyncMock(return_value=recorder(log)))
    for name in ("handle_organization_events", "handle_followers_events", "handle_statuses_events"):
        monkeypatch.setattr(organization_account, name, AsyncMock(side_effect=lambda name=name: log.append(name)))

    await organization_account.OrganizationAccount({}, lambda: log.append("ready"))

    assert log[:2] == ["schema", "ready"]
    assert sorted(log[2:]) == ["handle_followers_events", "handle_organization_events", "handle_statuses_events"]

