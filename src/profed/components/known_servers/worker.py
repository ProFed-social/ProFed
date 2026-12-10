# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import logging
from datetime import datetime, timezone
from profed.core.message_bus import message_bus
from profed.core.workers import KeyedWorkers, claim_spread
from profed.federation.refresh import due_at as refresh_due_at
from profed.http.retry import due_at as retry_due_at, exhausted, leased
from profed.identity import is_local_url
from profed.topics.common import resolution_states
from profed.topics.known_server_resolution_topic import resolution_id
from . import fetch
from .storage import storage


logger = logging.getLogger(__name__)

_config = {}
_workers = None


def configure(config: dict) -> None:
    global _config
    _config = config


def is_ours(host: str) -> bool:
    return is_local_url(f"https://{host}/")


def workers() -> KeyedWorkers:
    global _workers
    if _workers is None:
        _workers = KeyedWorkers(step, name="known_servers")
    return _workers


async def publish(event_type: str, host: str, payload: dict) -> None:
    async with message_bus().topic("known_servers").publish() as emit:
        await emit(event_type=event_type, object_id=host, payload=payload)


async def resolved(state: str, host: str, cycle: int, attempt: int, next_due_at=None) -> bool:
    if state == "attempting":
        await claim_spread()

    async with message_bus().topic("known_server_resolution").publish() as emit:
        return (await emit(event_type=state,
                           object_id=host,
                           payload={"cycle": cycle,
                                    "attempt": attempt,
                                    "next_due_at": next_due_at.isoformat() if next_due_at is not None else None},
                           message_id=resolution_id(host, cycle, attempt, state))) is not None


def process_verb(info) -> str:
    return info.state if info.state in resolution_states() else "succeeded"


def next_round(claim: dict | None, now: datetime) -> tuple | None:
    def continued(claim) -> tuple:
        return (claim["cycle"], claim["attempt"] + 1)

    def waiting(claim) -> bool:
        return claim["next_due_at"] is not None and claim["next_due_at"] > now

    def retried(claim) -> bool:
        return claim["state"] == "failed" and not exhausted(claim["first_attempt_at"], now, _config)

    return ((0, 0)
            if claim is None else
            (None if leased(claim["attempted_at"], now, _config) else continued(claim))
            if claim["state"] == "attempting" else
            None
            if waiting(claim) else
            continued(claim)
            if retried(claim) else
            (claim["cycle"] + 1, 0))


def started_at(claim: dict | None, cycle: int, now: datetime) -> datetime:
    return (claim["first_attempt_at"]
            if claim is not None and claim["cycle"] == cycle and claim["first_attempt_at"] is not None else
            now)


def stable_since(info, known: dict | None, now: datetime) -> datetime:
    def kept(value, previous):
        return value is not None and value == previous

    return (known["stable_since"]
            if known is not None and (info.state != "read" or
                                      kept(info.etag, known.get("etag")) or
                                      kept(info.content_hash, known.get("content_hash"))) else
            now)


def carried(info, known: dict | None, now: datetime) -> dict:
    return {"checked_at": now.isoformat(),
            "stable_since": stable_since(info, known, now).isoformat(),
            "software": info.software or (known or {}).get("software"),
            "features": info.features,
            "last_modified": info.last_modified or (known or {}).get("last_modified"),
            "etag": info.etag or (known or {}).get("etag"),
            "content_hash": info.content_hash or (known or {}).get("content_hash")}


def given_up(info, now: datetime, first_attempt_at: datetime) -> bool:
    return info.state == "failed" and exhausted(first_attempt_at, now, _config)


def next_due_at(info, known: dict | None, now: datetime, attempt: int, first_attempt_at: datetime) -> datetime:
    return (retry_due_at(now, attempt + 1, _config, info.retry_after)
            if info.state == "failed" and not given_up(info, now, first_attempt_at) else
            refresh_due_at({"checked_at": now,
                            "stable_since": stable_since(info, known, now),
                            "last_modified": info.last_modified or (known or {}).get("last_modified")},
                           _config,
                           now))


async def check(host: str,
                known: dict | None,
                now: datetime,
                cycle: int,
                attempt: int,
                first_attempt_at: datetime) -> None:
    async def report(info):
        if info.state == "read":
            await publish("updated", host, carried(info, known, now))
        elif given_up(info, now, first_attempt_at):
            await publish("lost", host, {})

        await resolved(process_verb(info),
                       host,
                       cycle,
                       attempt,
                       next_due_at(info, known, now, attempt, first_attempt_at))

    await report(await fetch.perform(host, known))


async def step(key, queue) -> float | None:
    async def claim_and_check(claim, now, cycle, attempt):
        if await resolved("attempting", key, cycle, attempt):
            await check(key, await (await storage()).check_of(key), now, cycle, attempt, started_at(claim, cycle, now))

    async def due(claim, now, round_):
        if round_ is not None:
            await claim_and_check(claim, now, *round_)

    async def visit(claim, now):
        await due(claim, now, next_round(claim, now))

    while not queue.empty():
        queue.get_nowait()

    await visit(await (await storage()).claim_of(key), datetime.now(timezone.utc))

    return None

