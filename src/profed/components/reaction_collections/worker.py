# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio
import logging
import uuid
from datetime import datetime, timezone
from typing import Optional
from profed.core.message_bus import message_bus
from profed.http.client import HttpClient
from profed.http.retry import due_at
from profed.topics.incoming_activities_topic import publish_incoming
from . import fetch


logger = logging.getLogger(__name__)


QUEUE_SIZE = 1000

ACCEPT = "application/activity+json"

_queue: asyncio.Queue = asyncio.Queue(maxsize=QUEUE_SIZE)
_config: dict = {}


def configure(config: dict) -> None:
    global _config
    _config = config


def _now() -> datetime:
    return datetime.now(timezone.utc)


def message_id_of(reaction_url: str) -> uuid.UUID:
    return uuid.uuid5(uuid.NAMESPACE_URL, reaction_url)


async def _document(url: str) -> tuple:
    response = await HttpClient().get(url, headers={"Accept": ACCEPT}, raise_for_status=False)
    return (fetch.classify(response),
            response.json() if response.is_success else {},
            fetch.retry_hint(response))


async def _hand_on(reaction: dict) -> None:
    await publish_incoming(reaction["type"],
                           reaction["id"],
                           "",
                           reaction,
                           message_id_of(reaction["id"]))


async def _read(object_url: str, collection_url: str) -> tuple:
    state, collection, asked = await _document(collection_url)

    if state != "succeeded":
        return (state, 0, asked)

    items, following = fetch.start_of(collection)
    total = fetch.total_of(collection)
    seen = 0
    pages = 0

    while True:
        for reaction in fetch.reactions_of(items, object_url):
            await _hand_on(reaction)
        seen += len(items)
        pages += 1

        if following is None or fetch.enough(seen, pages, total, _config["max_pages"]):
            return ("succeeded", seen, None)

        state, document, asked = await _document(following)

        if state != "succeeded":
            return ("failed", seen, asked)

        items, following = fetch.page_of(document)


async def _report(state: str, object_url: str, next_due_at: Optional[datetime], cycle: int, attempt: int) -> None:
    async with message_bus().topic("reactions_resolution").publish() as publish:
        await publish(event_type=state,
                      object_id=object_url,
                      payload={"object_url": object_url,
                               "cycle": cycle,
                               "attempt": attempt,
                               "next_due_at": next_due_at.isoformat() if next_due_at is not None else None})


def _next_due_at(state: str, now: datetime) -> Optional[datetime]:
    return None if state == "tombstone" else now + _config["refresh_after"]


async def _failed(object_url: str, cycle: int, attempt: int, now: datetime, asked=None) -> None:
    await _report("failed", object_url, due_at(now, attempt + 1, _config, asked), cycle, attempt)


async def _settled(state: str, object_url: str, cycle: int, attempt: int, now: datetime, asked) -> None:
    await (_failed(object_url, cycle, attempt, now, asked)
           if state == "failed" else
           _report(state, object_url, _next_due_at(state, now), cycle, 0))


async def refresh(object_url: str, collection_url: str, cycle: int = 0, attempt: int = 0) -> None:
    now = _now()
    try:
        state, seen, asked = await _read(object_url, collection_url)
    except Exception:
        logger.warning("reaction_collections: could not read the reactions of %s", object_url, exc_info=True)
        await _failed(object_url, cycle, attempt, now)
    else:
        logger.info("reaction_collections: read %d entries for %s and got %s", seen, object_url, state)
        await _settled(state, object_url, cycle, attempt, now, asked)


async def enqueue(object_url: str, collection_url: str, cycle: int = 0, attempt: int = 0) -> None:
    try:
        _queue.put_nowait((object_url, collection_url, cycle, attempt))
    except asyncio.QueueFull:
        logger.warning("reaction_collections: queue is full, dropping %s", object_url)
        await _failed(object_url, cycle, attempt, _now())


async def run() -> None:
    while True:
        await refresh(*await _queue.get())
        _queue.task_done()

