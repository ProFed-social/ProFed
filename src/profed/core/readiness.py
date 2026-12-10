# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio
import logging
from typing import Callable, Iterable


logger = logging.getLogger(__name__)

RETRY_AFTER = "5"
NOT_READY_BODY = {"detail": "not ready"}

Ready = Callable[[], None]


class NotReady(RuntimeError):
    pass


class Readiness:
    def __init__(self, names: Iterable[str]):
        self._pending = set(names)
        self.opened = asyncio.Event()
        if not self._pending:
            self.opened.set()

    def pending(self) -> frozenset[str]:
        return frozenset(self._pending)

    def reporter(self, name: str) -> Ready:
        def ready() -> None:
            self._pending.discard(name)
            if not self._pending:
                self.opened.set()

        return ready

    async def watch(self, interval: float) -> None:
        async def opened_within() -> bool:
            try:
                await asyncio.wait_for(self.opened.wait(), interval)
                return True
            except asyncio.TimeoutError:
                return False

        while not await opened_within():
            logger.error("components still not ready after %s s: %s", interval, self.pending())

