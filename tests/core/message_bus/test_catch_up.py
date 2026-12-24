# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio

import pytest

from profed.core.message_bus import CatchUp


async def broken():
    raise ValueError("broken")


async def test_waiting_ends_when_everything_was_read():
    catch_up = CatchUp()
    task = catch_up.watch(asyncio.create_task(asyncio.sleep(60)))
    catch_up.event.set()

    await asyncio.wait_for(catch_up.wait(), 1)

    assert not task.done()
    task.cancel()


async def test_waiting_ends_with_the_error_of_the_reading_task():
    catch_up = CatchUp()
    catch_up.watch(asyncio.create_task(broken()))

    with pytest.raises(ValueError, match="broken"):
        await asyncio.wait_for(catch_up.wait(), 1)


async def test_a_task_that_ended_without_an_error_is_no_reason_to_stop_waiting():
    catch_up = CatchUp()
    catch_up.watch(asyncio.create_task(asyncio.sleep(0)))

    with pytest.raises(TimeoutError):
        await asyncio.wait_for(catch_up.wait(), 0.05)


async def test_waiting_goes_on_without_a_task_to_watch():
    catch_up = CatchUp()
    asyncio.get_running_loop().call_later(0.01, catch_up.event.set)

    await asyncio.wait_for(catch_up.wait(), 1)

