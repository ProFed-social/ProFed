# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest
from unittest.mock import AsyncMock, Mock
from profed.components.api.c2s import v1


@pytest.mark.asyncio
async def test_the_initializer_prepares_the_projection_before_rebuilding_it(monkeypatch):
    order = []
    projection = Mock(init=AsyncMock(side_effect=lambda c: order.append("init")),
                      rebuild=AsyncMock(side_effect=lambda: order.append("rebuild")))
    monkeypatch.setattr(v1.asyncio, "create_task", lambda coro, name=None: coro.close())

    await v1._projection_initializer(projection, AsyncMock(), "probe")({"host": "db"})

    assert order == ["init", "rebuild"]
    projection.init.assert_awaited_once_with({"host": "db"})


async def test_whoever_starts_the_projections_gets_hold_of_all_of_them(monkeypatch):
    monkeypatch.setattr(v1, "init_media_storage", AsyncMock())
    monkeypatch.setattr(v1, "_projection_initializer", lambda projection, handle, name: AsyncMock(return_value=name))
    monkeypatch.setattr(v1, "get_active", lambda routers, deactivate: [])

    assert await v1.init({}, []) == ["c2s_v1_preferences", "c2s_v1_user_statuses", "c2s_v1_reaction_formats"]


async def test_the_initializer_hands_out_the_task_that_follows_the_topic():
    projection = Mock(init=AsyncMock(), rebuild=AsyncMock())

    task = await v1._projection_initializer(projection, AsyncMock(return_value="done"), "probe")({})

    assert (task.get_name(), await task) == ("probe", "done")

