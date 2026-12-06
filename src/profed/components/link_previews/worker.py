# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import logging
from datetime import datetime, timezone
from profed.core.message_bus import message_bus
from profed.core.workers import KeyedWorkers
from profed.topics.link_preview_resolution_topic import claim_id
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


async def claimed(link_url: str, cycle: int, attempt: int) -> bool:
    async with message_bus().topic("link_preview_resolution").publish() as emit:
        return (await emit(event_type="claimed",
                           object_id=link_url,
                           payload={"cycle": cycle, "attempt": attempt},
                           message_id=claim_id(link_url, cycle, attempt))) is not None


def next_attempt(claim: dict | None, cycle: int, now: datetime) -> int | None:
    return (0
            if claim is None or claim["cycle"] < cycle else
            None
            if claim["cycle"] > cycle or claim["claimed_at"] + cfg["claim_timeout"] > now else
            claim["attempt"] + 1)


def stable_since(result, known: dict | None, now: datetime) -> datetime:
    def kept(value, previous):
        return value is not None and value == previous

    return (known["stable_since"]
            if known is not None and (result.state != "read" or
                                      kept(result.etag, known.get("etag")) or
                                      kept(result.content_hash, known.get("content_hash"))) else
            now)


def carried(result, known: dict | None, now: datetime, cycle: int, failures: int) -> dict:
    return {"cycle": cycle,
            "failures": failures,
            "checked_at": now.isoformat(),
            "stable_since": stable_since(result, known, now).isoformat(),
            "card": result.card,
            "last_modified": result.last_modified or (known or {}).get("last_modified"),
            "etag": result.etag or (known or {}).get("etag"),
            "content_hash": result.content_hash or (known or {}).get("content_hash")}


def verb_of(result) -> str:
    return ("gone"
            if result.state == "gone" else
            "unchanged"
            if result.state == "unchanged" else
            "fetched"
            if result.card is not None else
            "absent")


async def failed(link_url: str, known: dict | None, now: datetime, cycle: int) -> None:
    async def report(failures, payload):
        await publish("unreachable", link_url, payload)

        if failures >= int(cfg["give_up_after"]):
            await publish("lost", link_url, payload)

    async def with_failures(failures):
        await report(failures, carried(fetch.Fetched("failed"), known, now, cycle, failures))

    await with_failures((known or {}).get("failures", 0) + 1)


async def check(link_url: str, known: dict | None, now: datetime, cycle: int) -> None:
    async def publish_result(result):
        if result.state == "failed":
            await failed(link_url, known, now, cycle)
        else:
            await publish(verb_of(result), link_url, carried(result, known, now, cycle, 0))

    await publish_result(await fetch.perform(link_url, known))


async def step(key, queue) -> float | None:
    def next_cycle(known):
        return 0 if known is None else known["cycle"] + 1

    async def claim_and_check(known, now, cycle, attempt):
        if attempt is not None and await claimed(key, cycle, attempt):
            await check(key, known, now, cycle)

    async def claim_for(known, now, cycle):
        await claim_and_check(known,
                              now,
                              cycle,
                              next_attempt(await (await storage()).claim_of(key), cycle, now))

    async def due(known, now):
        if known is None or known["next_due_at"] <= now:
            await claim_for(known, now, next_cycle(known))

    while not queue.empty():
        queue.get_nowait()

    await due(await (await storage()).preview_of(key), datetime.now(timezone.utc))

    return None

