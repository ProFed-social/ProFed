# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import hashlib
import logging
import uuid
from datetime import datetime, timezone
from typing import Optional
from profed.core.message_bus import message_bus
from profed.core.workers import KeyedWorkers, claim_spread
from profed.federation import pages
from profed.federation.refresh import due_at as refresh_due_at
from profed.http.client import HttpClient
from profed.http.documents import document_of
from profed.http.retry import due_at as retry_due_at, exhausted, leased
from profed.topics.incoming_activities_topic import canonical_incoming, publish_incoming
from profed.topics.reactions_resolution_topic import claim_id, resolution_id
from . import fetch
from .storage import storage


logger = logging.getLogger(__name__)


ACCEPT = "application/activity+json"

_config: dict = {}
_workers = None


def configure(config: dict) -> None:
    global _config
    _config = config


def workers() -> KeyedWorkers:
    global _workers
    if _workers is None:
        _workers = KeyedWorkers(step, name="reaction_collections")
    return _workers


def _now() -> datetime:
    return datetime.now(timezone.utc)


def message_id_of(reaction_url: str) -> uuid.UUID:
    return uuid.uuid5(uuid.NAMESPACE_URL, reaction_url)


def digest_of(reaction_urls: list) -> str:
    return hashlib.sha256("\n".join(sorted(reaction_urls)).encode()).hexdigest()


async def claimed(object_url: str, collection_url: str, cycle: int, attempt: int) -> bool:
    await claim_spread()

    async with message_bus().topic("reactions_resolution").publish() as publish:
        return await publish(event_type="attempting",
                             object_id=object_url,
                             payload={"object_url": object_url,
                                      "collection_url": collection_url,
                                      "cycle": cycle,
                                      "attempt": attempt},
                             message_id=claim_id(object_url, cycle, attempt)) is not None


async def _document(url: str) -> tuple:
    response = await HttpClient().get(url, headers={"Accept": ACCEPT}, raise_for_status=False)

    try:
        document = document_of(response) if response.is_success else {}
        return fetch.classify(response), document if isinstance(document, dict) else {}, fetch.retry_hint(response)
    except ValueError as error:
        logger.warning("could not read the collection %s: %s", url, error)
        return "failed", {}, None


async def _hand_on(reaction: dict) -> None:
    event_type, reaction_id, canonical = canonical_incoming(reaction)
    await publish_incoming(event_type, reaction_id, "", canonical, message_id_of(reaction_id))


async def _read(object_url: str, collection_url: str) -> tuple:
    state, collection, asked = await _document(collection_url)

    if state != "succeeded":
        return (state, 0, asked, None)

    items, following = pages.start_of(collection)
    total = pages.total_of(collection)
    seen = 0
    read = 0
    urls: list = []

    while True:
        for reaction in fetch.reactions_of(items, object_url):
            urls.append(reaction["id"])
            await _hand_on(reaction)
        seen += len(items)
        read += 1

        if following is None or pages.enough(seen, read, total, _config["max_pages"]):
            return ("succeeded", seen, None, digest_of(urls))

        state, document, asked = await _document(following)

        if state != "succeeded":
            return ("failed", seen, asked, None)

        items, following = pages.page_of(document)


def next_round(claim: Optional[dict], now: datetime) -> Optional[tuple]:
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


def started_at(claim: Optional[dict], cycle: int, now: datetime) -> datetime:
    return (claim["first_attempt_at"]
            if claim is not None and claim["cycle"] == cycle and claim["first_attempt_at"] is not None else
            now)


def stable_since(content_hash: Optional[str], known: Optional[dict], now: datetime) -> datetime:
    def unchanged(known) -> bool:
        return content_hash is None or content_hash == known.get("content_hash")

    return (known["stable_since"]
            if known is not None and known.get("stable_since") is not None and unchanged(known) else
            now)


def next_due_at(state: str,
                content_hash: Optional[str],
                known: Optional[dict],
                now: datetime,
                attempt: int,
                first_attempt_at: datetime,
                asked) -> Optional[datetime]:
    return (None
            if state == "tombstone" else
            retry_due_at(now, attempt + 1, _config, asked)
            if state == "failed" and not exhausted(first_attempt_at, now, _config) else
            refresh_due_at({"checked_at": now,
                            "stable_since": stable_since(content_hash, known, now),
                            "last_modified": None},
                           _config,
                           now))


async def _report(state: str,
                  object_url: str,
                  due_at: Optional[datetime],
                  cycle: int,
                  attempt: int,
                  since: datetime,
                  content_hash: Optional[str]) -> None:
    async with message_bus().topic("reactions_resolution").publish() as publish:
        await publish(event_type=state,
                      object_id=object_url,
                      payload={"object_url": object_url,
                               "cycle": cycle,
                               "attempt": attempt,
                               "next_due_at": due_at.isoformat() if due_at is not None else None,
                               "stable_since": since.isoformat(),
                               "content_hash": content_hash},
                      message_id=resolution_id(object_url, cycle, attempt, state))


async def check(object_url: str,
                collection_url: str,
                known: Optional[dict],
                now: datetime,
                cycle: int,
                attempt: int,
                first_attempt_at: datetime) -> None:
    async def reported(state, asked, content_hash) -> None:
        await _report(state,
                      object_url,
                      next_due_at(state, content_hash, known, now, attempt, first_attempt_at, asked),
                      cycle,
                      attempt,
                      stable_since(content_hash, known, now),
                      content_hash or (known or {}).get("content_hash"))

    try:
        state, seen, asked, content_hash = await _read(object_url, collection_url)
    except Exception:
        logger.warning("reaction_collections: could not read the reactions of %s", object_url, exc_info=True)
        await reported("failed", None, None)
    else:
        logger.info("reaction_collections: read %d entries for %s and got %s", seen, object_url, state)
        await reported(state, asked, content_hash)


async def step(key, queue) -> Optional[float]:
    async def claim_and_check(collection_url, known, now, cycle, attempt) -> None:
        if await claimed(key, collection_url, cycle, attempt):
            await check(key, collection_url, known, now, cycle, attempt, started_at(known, cycle, now))

    async def due(collection, known, now, round_) -> None:
        if round_ is not None:
            await claim_and_check(collection["collection_url"], known, now, *round_)

    async def visit(collection, known, now) -> None:
        if collection is not None:
            await due(collection, known, now, next_round(known, now))

    while not queue.empty():
        queue.get_nowait()

    await visit(await (await storage()).collection_of(key), await (await storage()).claim_of(key), _now())

    return None

