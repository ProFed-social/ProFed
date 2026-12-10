# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import logging
from datetime import datetime, timezone
from profed.core.message_bus import message_bus
from profed.core.workers import KeyedWorkers, claim_spread
from profed.federation.refresh import due_at as refresh_due_at
from profed.http.retry import due_at as retry_due_at, exhausted, leased
from profed.topics.common import resolution_states
from profed.topics.link_preview_resolution_topic import resolution_id
from . import fetch
from .config import cfg
from .storage import storage


logger = logging.getLogger(__name__)

_workers = None


def workers() -> KeyedWorkers:
    global _workers
    if _workers is None:
        _workers = KeyedWorkers(step, name="link_previews")
    return _workers


async def publish(event_type: str, link_url: str, payload: dict) -> None:
    async with message_bus().topic("link_previews").publish() as emit:
        await emit(event_type=event_type, object_id=link_url, payload=payload)


async def resolved(state: str, link_url: str, cycle: int, attempt: int, next_due_at=None) -> bool:
    if state == "attempting":
        await claim_spread()

    async with message_bus().topic("link_preview_resolution").publish() as emit:
        return (await emit(event_type=state,
                           object_id=link_url,
                           payload={"cycle": cycle,
                                    "attempt": attempt,
                                    "next_due_at": next_due_at.isoformat() if next_due_at is not None else None},
                           message_id=resolution_id(link_url, cycle, attempt, state))) is not None


def process_verb(result) -> str:
    return result.state if result.state in resolution_states() else "succeeded"


def next_round(claim: dict | None, now: datetime) -> tuple | None:
    def continued(claim) -> tuple:
        return (claim["cycle"], claim["attempt"] + 1)

    def waiting(claim) -> bool:
        return claim["next_due_at"] is not None and claim["next_due_at"] > now

    def retried(claim) -> bool:
        return claim["state"] == "failed" and not exhausted(claim["first_attempt_at"], now, cfg)

    return ((0, 0)
            if claim is None else
            (None if leased(claim["attempted_at"], now, cfg) else continued(claim))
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


def stable_since(result, known: dict | None, now: datetime) -> datetime:
    def kept(value, previous):
        return value is not None and value == previous

    return (known["stable_since"]
            if known is not None and (result.state != "read" or
                                      kept(result.etag, known.get("etag")) or
                                      kept(result.content_hash, known.get("content_hash"))) else
            now)


def carried(result, known: dict | None, now: datetime) -> dict:
    return {"checked_at": now.isoformat(),
            "stable_since": stable_since(result, known, now).isoformat(),
            "card": result.card,
            "last_modified": result.last_modified or (known or {}).get("last_modified"),
            "etag": result.etag or (known or {}).get("etag"),
            "content_hash": result.content_hash or (known or {}).get("content_hash")}


def content_verb(result) -> str | None:
    return ("gone"
            if result.state in ("not_found", "tombstone") else
            None
            if result.state in ("failed", "unchanged") else
            "fetched"
            if result.card is not None else
            "absent")


def content_due_at(result, known: dict | None, now: datetime) -> datetime:
    return refresh_due_at({"checked_at": now,
                           "stable_since": stable_since(result, known, now),
                           "last_modified": result.last_modified or (known or {}).get("last_modified")},
                          cfg,
                          now)


def next_due_at(result, known: dict | None, now: datetime, attempt: int, first_attempt_at: datetime) -> datetime:
    return (now + cfg["absent_wait"]
            if result.state == "failed" and exhausted(first_attempt_at, now, cfg) else
            retry_due_at(now, attempt + 1, cfg, result.retry_after)
            if result.state == "failed" else
            now + cfg["absent_wait"]
            if content_verb(result) in ("absent", "gone") else
            content_due_at(result, known, now))


async def check(link_url: str,
                known: dict | None,
                now: datetime,
                cycle: int,
                attempt: int,
                first_attempt_at: datetime) -> None:
    async def report(result, verb):
        if verb is not None:
            await publish(verb, link_url, carried(result, known, now))

        await resolved(process_verb(result),
                       link_url,
                       cycle,
                       attempt,
                       next_due_at(result, known, now, attempt, first_attempt_at))

    async def reported(result):
        await report(result, content_verb(result))

    await reported(await fetch.perform(link_url, known))


async def step(key, queue) -> float | None:
    async def claim_and_check(claim, now, cycle, attempt):
        if await resolved("attempting", key, cycle, attempt):
            await check(key,
                        await (await storage()).preview_of(key),
                        now,
                        cycle,
                        attempt,
                        started_at(claim, cycle, now))

    async def due(claim, now, round_):
        if round_ is not None:
            await claim_and_check(claim, now, *round_)

    async def visit(claim, now):
        await due(claim, now, next_round(claim, now))

    while not queue.empty():
        queue.get_nowait()

    await visit(await (await storage()).claim_of(key), datetime.now(timezone.utc))

    return None

