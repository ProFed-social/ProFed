# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio
from unittest.mock import AsyncMock, Mock

import pytest

from profed.components import api


@pytest.fixture
def started(monkeypatch):
    def starting(**coroutines):
        def init(side):
            async def _init(config, deactivate):
                return [asyncio.create_task(coroutine) for coroutine in coroutines.get(side, [])]

            return _init

        for side in ("s2s", "c2s"):
            monkeypatch.setattr(getattr(api, side), "init", init(side))

    return starting


async def failing():
    raise ConnectionError("the database hung up")


async def endless():
    await asyncio.Event().wait()


@pytest.mark.parametrize("side", ["s2s", "c2s"])
async def test_the_api_ends_with_the_first_projection_that_fails(started, side):
    started(**{"s2s": [endless()], "c2s": [endless()], side: [endless(), failing()]})

    with pytest.raises(ConnectionError, match="hung up"):
        await asyncio.wait_for(api.Api({}, Mock()), 1)


async def test_the_api_is_ready_while_its_projections_follow_their_topics(started):
    ready = asyncio.Event()
    started(s2s=[endless()], c2s=[endless()])
    running = asyncio.create_task(api.Api({}, ready.set))

    await asyncio.wait_for(ready.wait(), 1)
    await asyncio.sleep(0)

    assert not running.done()
    running.cancel()


async def test_an_api_without_projections_is_ready_and_done(started):
    ready = Mock()
    started()

    await asyncio.wait_for(api.Api({}, ready), 1)

    ready.assert_called_once_with()


async def test_a_side_that_is_switched_off_is_not_started(monkeypatch):
    s2s, c2s = AsyncMock(return_value=[]), AsyncMock(return_value=[])
    monkeypatch.setattr(api.s2s, "init", s2s)
    monkeypatch.setattr(api.c2s, "init", c2s)

    await api.Api({"deactivate_routers": "s2s c2s_v1_media"}, Mock())

    s2s.assert_not_awaited()
    c2s.assert_awaited_once_with({"deactivate_routers": "s2s c2s_v1_media"}, ["v1_media"])

