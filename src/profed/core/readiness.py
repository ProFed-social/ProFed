# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio
import logging
from time import monotonic
from typing import Callable, Iterable


logger = logging.getLogger(__name__)

RETRY_AFTER = "5"
NOT_READY_BODY = {"detail": "not ready"}

Ready = Callable[[], None]


class NotReady(RuntimeError):
    pass


class Readiness:
    def __init__(self, names: Iterable[str]):
        self._names = tuple(names)
        self._pending = set(self._names)
        self._started = monotonic()
        self.opened = asyncio.Event()
        if not self._pending:
            self._open()

    def pending(self) -> frozenset[str]:
        return frozenset(self._pending)

    def _elapsed(self) -> float:
        return monotonic() - self._started

    def _listed(self) -> str:
        return ", ".join(self._names)

    def _open(self) -> None:
        self.opened.set()
        logger.info("ready: %d components in %.1f s (%s)", len(self._names), self._elapsed(), self._listed())

    def reporter(self, name: str) -> Ready:
        def ready() -> None:
            logger.debug("%s ready after %.1f s", name, self._elapsed())
            self._pending.discard(name)
            if not self._pending and not self.opened.is_set():
                self._open()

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

