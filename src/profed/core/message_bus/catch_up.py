# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio


class CatchUp:
    def __init__(self):
        self.event = asyncio.Event()
        self.watched: list[asyncio.Task] = []

    def watch(self, task: asyncio.Task) -> asyncio.Task:
        self.watched.append(task)
        return task

    async def wait(self) -> None:
        def failures() -> list[BaseException | None]:
            return [task.exception()
                    for task in self.watched
                    if task.done() and not task.cancelled()]

        waiter = asyncio.ensure_future(self.event.wait())
        try:
            await asyncio.wait({waiter, *self.watched}, return_when=asyncio.FIRST_COMPLETED)
            for failure in failures():
                if failure is not None:
                    raise failure
            await waiter
        finally:
            if not waiter.done():
                waiter.cancel()

