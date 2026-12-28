# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Awaitable, Callable, Optional
from profed.core.workers import KeyedWorkers, claim_spread, jittered_sleep
from profed.federation.claims import ClaimStorage
from profed.http.retry import due_at as retry_due_at, exhausted, leased
from profed.topics.common import resolution_states


logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Outcome:
    state: str
    next_due_at: Optional[datetime] = None
    retry_after: Optional[str] = None
    learned: dict = field(default_factory=dict)


def next_round(subject: dict, now: datetime, config: dict) -> Optional[dict]:
    def opened(cycle: int) -> dict:
        return {**subject, "cycle": cycle, "attempt": 0, "first_attempt_at": now}

    def continued() -> dict:
        return {**subject, "attempt": subject["attempt"] + 1, "first_attempt_at": subject["first_attempt_at"] or now}

    def waiting() -> bool:
        return subject["next_due_at"] is not None and subject["next_due_at"] > now

    def retried() -> bool:
        return subject["state"] == "failed" and not exhausted(subject["first_attempt_at"], now, config)

    return (opened(0)
            if subject["cycle"] is None else
            (None if leased(subject["attempted_at"], now, config) else continued())
            if subject["state"] == "attempting" else
            None
            if waiting() else
            continued()
            if retried() else
            opened(subject["cycle"] + 1))


def given_up(turn: dict, now: datetime, config: dict) -> bool:
    return exhausted(turn["first_attempt_at"], retry_due_at(now, turn["attempt"] + 1, config), config)


def make_rounds(name: str,
                config: dict,
                storage: Callable[[], Awaitable[ClaimStorage]],
                publish: Callable[[str, str, dict], Awaitable[bool]],
                look: Callable[[dict, datetime], Awaitable[Outcome]]) -> tuple:
    def scheduled(turn: dict, next_due_at: Optional[datetime]) -> dict:
        return {"cycle": turn["cycle"],
                "attempt": turn["attempt"],
                "next_due_at": next_due_at.isoformat() if next_due_at is not None else None}

    def due_after(outcome: Outcome, turn: dict, now: datetime) -> Optional[datetime]:
        return (retry_due_at(now, turn["attempt"] + 1, config, outcome.retry_after)
                if outcome.state == "failed" and not given_up(turn, now, config) else
                outcome.next_due_at)

    async def claimed(object_id: str, turn: dict) -> bool:
        await claim_spread()

        return await publish("attempting", object_id, scheduled(turn, None))

    async def settle(object_id: str, turn: dict, now: datetime, outcome: Outcome) -> None:
        await publish(outcome.state if outcome.state in resolution_states() else "succeeded",
                      object_id,
                      {**outcome.learned, **scheduled(turn, due_after(outcome, turn, now))})

    async def step(object_id: str, queue) -> Optional[float]:
        async def visit(subject: Optional[dict], now: datetime) -> None:
            turn = next_round(subject, now, config) if subject is not None else None

            if turn is not None and await claimed(object_id, turn):
                await settle(object_id, turn, now, await look(turn, now))

        while not queue.empty():
            queue.get_nowait()

        await visit(await (await storage()).subject_of(object_id), datetime.now(timezone.utc))

        return None

    workers = KeyedWorkers(step, name=name)

    async def submit_due() -> int:
        return len([workers.submit(object_id, object_id)
                    for object_id in await (await storage()).due(datetime.now(timezone.utc),
                                                                 timedelta(seconds=config["lease"]))])

    return step, workers, submit_due


async def watch(name: str, sweep: Callable[[], Awaitable[int]], config: dict, sleep=jittered_sleep) -> None:
    while True:
        try:
            logger.info("%s: %d submitted", name, await sweep())
        except Exception:
            logger.exception("%s: sweep failed", name)

        await sleep(config["sweep_interval"])

