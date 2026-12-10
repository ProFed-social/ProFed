# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, MagicMock
from profed.components import reaction_collections as component
from profed.components.reaction_collections import projection, resolution, storage, worker


CONFIG = {"lease": 300.0, "sweep_interval": 3600.0, "max_pages": 500}


@pytest.fixture
def order(monkeypatch):
    seen: list = []

    async def rebuild():
        seen.append("rebuild")

    async def tail():
        seen.append("tail")

    async def watch(config):
        seen.append("watch")

    @asynccontextmanager
    async def batched():
        seen.append("batching")
        yield

    monkeypatch.setattr(storage, "init", AsyncMock())
    monkeypatch.setattr(storage,
                        "storage",
                        AsyncMock(return_value=MagicMock(ensure_schema=AsyncMock(), batched=batched)))
    monkeypatch.setattr(projection, "rebuild", rebuild)
    monkeypatch.setattr(projection, "handle_events", tail)
    monkeypatch.setattr(resolution, "rebuild", rebuild)
    monkeypatch.setattr(resolution, "handle_events", tail)
    monkeypatch.setattr(component, "watch", watch)
    monkeypatch.setattr(worker, "workers", lambda: MagicMock(start=lambda *keys: seen.append("start")))
    return seen


@pytest.mark.asyncio
async def test_the_component_starts_its_workers(order):
    await component.ReactionCollections(dict(CONFIG), lambda: order.append("ready"))

    assert "start" in order


@pytest.mark.asyncio
async def test_the_component_catches_up_before_it_reports_ready(order):
    await component.ReactionCollections(dict(CONFIG), lambda: order.append("ready"))

    assert order.index("rebuild") < order.index("ready")


@pytest.mark.asyncio
async def test_the_component_fetches_nothing_before_it_is_ready(order):
    await component.ReactionCollections(dict(CONFIG), lambda: order.append("ready"))

    assert order.index("ready") < order.index("start") < order.index("watch")


@pytest.mark.asyncio
async def test_the_component_batches_the_writes_of_its_rebuild(order):
    await component.ReactionCollections(dict(CONFIG), lambda: order.append("ready"))

    assert order.index("batching") < order.index("rebuild") < order.index("ready")

