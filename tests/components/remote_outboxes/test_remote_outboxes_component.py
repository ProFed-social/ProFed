# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from contextlib import asynccontextmanager
from datetime import timedelta
from unittest.mock import AsyncMock, MagicMock

import pytest

from profed.components import remote_outboxes as component
from profed.components.remote_outboxes import claims, instance_key, projections, storage, worker


def parts() -> list[tuple]:
    return [*((projections, f"rebuild_{name}", f"handle_{name}")
              for name in ("followers", "remote_actors", "arrivals", "people", "organizations")),
            (claims, "rebuild", "handle_events"),
            (instance_key, "rebuild", "handle_events")]


@pytest.fixture
def order(monkeypatch):
    seen: list = []

    def noted(what):
        async def note():
            seen.append(what)

        return note

    async def watch(name, sweep, config):
        seen.append(("watch", sweep))

    @asynccontextmanager
    async def batched():
        seen.append("batching")
        yield

    async def ensure_schema(min_wait):
        seen.append(("schema", min_wait))

    monkeypatch.setattr(storage, "init", AsyncMock())
    monkeypatch.setattr(storage,
                        "storage",
                        AsyncMock(return_value=MagicMock(ensure_schema=ensure_schema, batched=batched)))
    for module, rebuild, tail in parts():
        monkeypatch.setattr(module, rebuild, noted("rebuild"))
        monkeypatch.setattr(module, tail, noted("tail"))
    monkeypatch.setattr(component, "watch", watch)
    monkeypatch.setattr(worker, "workers", MagicMock(start=lambda *keys: seen.append("start")))

    return seen


async def test_the_component_catches_up_then_reports_ready_then_reads(order):
    await component.RemoteOutboxes({"min_wait": timedelta(days=1)}, lambda: order.append("ready"))

    assert order == [("schema", timedelta(days=1)),
                     "batching",
                     *["rebuild"] * 7,
                     "ready",
                     "start",
                     *["tail"] * 7,
                     ("watch", worker.sweep)]


def test_the_component_starts_with_the_others():
    assert component.using_schemata == ["remote_outboxes"]

