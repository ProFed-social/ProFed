# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest


@pytest.mark.asyncio
async def test_the_newest_event_of_a_type_is_found(bus):
    topic = bus.topic("test")

    async with topic.publish() as publish:
        await publish("Tick", "", {})
        await publish("created", "o1", {})
        await publish("Tick", "", {})
        await publish("created", "o2", {})

    assert await topic.last_of("Tick") == 3


@pytest.mark.asyncio
async def test_a_type_that_never_came_gives_zero(bus):
    topic = bus.topic("test")

    async with topic.publish() as publish:
        await publish("created", "o1", {})

    assert await topic.last_of("Tick") == 0

