# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from unittest.mock import AsyncMock, MagicMock

from profed.components import actor_extractor
from profed.components.actor_extractor import changes, storage


async def test_every_source_is_followed_once_the_projections_are_rebuilt(monkeypatch):
    sources = ("remote_actors_handle_events", "person_handle_events", "incoming_handle_events", "raw_handle_events")
    store = MagicMock(ensure_schema=AsyncMock())
    ready = MagicMock()
    monkeypatch.setattr(storage, "init", AsyncMock())
    monkeypatch.setattr(storage, "storage", AsyncMock(return_value=store))
    followed = AsyncMock()
    monkeypatch.setattr(changes, "handle_events", followed)
    for name in (*sources, "remote_actors_rebuild", "person_rebuild"):
        monkeypatch.setattr(actor_extractor, name, AsyncMock())

    await actor_extractor.ActorExtractor({}, ready)

    ready.assert_called_once_with()
    followed.assert_awaited_once_with()
    for name in sources:
        getattr(actor_extractor, name).assert_awaited_once_with()

