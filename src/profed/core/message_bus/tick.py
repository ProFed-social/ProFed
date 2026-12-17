# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio

from .source_key import source_key


TICK = "Tick"


def tick_source():
    return source_key("tick")


class Ticker:
    def __init__(self, topic, interval: float):
        self._topic = topic
        self._interval = interval
        self._last_tick = 0
        self._head = 0
        self._tasks = []

    def _observe_tick(self, sequence_id):
        self._last_tick = sequence_id

    def _observe_event(self, sequence_id):
        self._head = sequence_id

    def observe(self, sequence_id: int, event_type: str) -> None:
        (self._observe_tick
         if event_type == TICK else
         self._observe_event)(sequence_id)

    async def _caught_up(self) -> None:
        self._last_tick = max(self._last_tick, await self._topic.last_of(TICK))

    async def emit_tick_if_pending(self) -> None:
        async def published():
            async with self._topic.publish() as publish:
                return await publish(TICK, "", {}, message_id=tick_source().message_id(self._last_tick))

        if self._head > self._last_tick and await published() is None:
            await self._caught_up()

    async def _resumed(self) -> int:
        self._head = await self._topic.head()
        await self._caught_up()
        return self._head

    async def _track(self) -> None:
        async for sequence_id, event_type, *rest in self._topic.subscribe(await self._resumed()):
            self.observe(sequence_id, event_type)

    async def _emit_loop(self) -> None:
        while True:
            await asyncio.sleep(self._interval)
            await self.emit_tick_if_pending()

    def start(self) -> None:
        self._tasks = [asyncio.create_task(self._track(), name="tick-track"),
                       asyncio.create_task(self._emit_loop(), name="tick-emit")]

    async def aclose(self) -> None:
        if self._tasks:
            for task in self._tasks:
                task.cancel()
            await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks = []


def start_tickers(bus, cfg, topic_names):
    def interval_for(name: str) -> float:
        def configured() -> float:
            return float(cfg.get(f"tick_interval_{name}", cfg.get("tick_interval", 10)))
        return configured() if configured() > 0 else 10

    async def aclose(tickers: list[Ticker]):
        await asyncio.gather(*(ticker.aclose() for ticker in tickers))

    def started(tickers: list[Ticker]):
        for ticker in tickers:
            ticker.start()
        return aclose(tickers)

    return started([Ticker(bus.topic(name), interval_for(name)) for name in topic_names])

