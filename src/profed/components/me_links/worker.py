# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import logging
import hashlib
from datetime import datetime, timezone
from profed.core.message_bus import message_bus
from profed.core.workers import KeyedWorkers, claim_spread
from profed.federation.refresh import due_at as refresh_due_at
from profed.http.retry import due_at as retry_due_at, exhausted, leased
from profed.identity import is_local_url
from profed.topics.common import resolution_states
from profed.topics.me_link_resolution_topic import resolution_id
from profed.topics.me_links_topic import link_id
from . import fetch, instance_key
from .storage import storage


logger = logging.getLogger(__name__)

_config = {}
_workers = None


def configure(config: dict) -> None:
    global _config
    _config = config


def workers() -> KeyedWorkers:
    global _workers
    if _workers is None:
        _workers = KeyedWorkers(step, name="me_links")
    return _workers


async def publish(event_type: str, actor_url: str, link_url: str, payload: dict) -> None:
    async with message_bus().topic("me_links").publish() as emit:
        await emit(event_type=event_type, object_id=link_id(actor_url, link_url), payload=payload)


async def resolved(state: str, actor_url: str, link_url: str, cycle: int, attempt: int, next_due_at=None) -> bool:
    if state == "attempting":
        await claim_spread()

    async with message_bus().topic("me_link_resolution").publish() as emit:
        return (await emit(event_type=state,
                           object_id=link_id(actor_url, link_url),
                           payload={"cycle": cycle,
                                    "attempt": attempt,
                                    "next_due_at": next_due_at.isoformat() if next_due_at is not None else None},
                           message_id=resolution_id(actor_url, link_url, cycle, attempt, state))) is not None


def process_verb(page) -> str:
    return page.state if page.state in resolution_states() else "succeeded"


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


def _stable_since(page, known: dict | None, now: datetime) -> datetime:
    def kept(value, previous):
        return value is not None and value == previous

    return (known["stable_since"]
            if known is not None and (page.state != "read" or
                                      kept(page.etag, known.get("etag")) or
                                      kept(page.content_hash, known.get("content_hash"))) else
            now)


def next_due_at(page, known: dict | None, now: datetime, attempt: int, first_attempt_at: datetime) -> datetime:
    return (retry_due_at(now, attempt + 1, _config, page.retry_after)
            if page.state == "failed" and not exhausted(first_attempt_at, now, _config) else
            refresh_due_at({"checked_at": now,
                            "stable_since": _stable_since(page, known, now),
                            "last_modified": page.last_modified or (known or {}).get("last_modified")},
                           _config,
                           now))


async def _publish_result(actor_url, profile_url, link_url, state, page, known, now) -> None:
    await publish(state,
                  actor_url,
                  link_url,
                  {"profile_url": profile_url,
                   "checked_at": now.isoformat(),
                   "stable_since": _stable_since(page, known, now).isoformat(),
                   "last_modified": page.last_modified or (known or {}).get("last_modified"),
                   "etag": page.etag or (known or {}).get("etag"),
                   "content_hash": page.content_hash or (known or {}).get("content_hash")})


def _state_of(page, known, profile_urls: list[str]) -> str | None:
    return (None
            if page.state in ("failed", "unchanged") else
            "gone"
            if page.state in ("not_found", "tombstone") else
            "verified"
            if any(fetch.points_back(page.links, profile_url) for profile_url in profile_urls) else
            "unverified")


async def _local_page(link_url: str) -> fetch.Page:
    def fetch_page(link_url, links):
        return fetch.Page("read", links, content_hash=hashlib.sha256("\n".join(links).encode()).hexdigest())

    return fetch_page(link_url, links=sorted(await (await storage()).links_from_profile(link_url)))


async def check(actor_url: str,
                profile_url: str,
                link_url: str,
                now: datetime,
                cycle: int,
                attempt: int,
                first_attempt_at: datetime) -> None:
    async def f_known(actor_url, link_url):
        return link_url, (await (await storage()).verification(actor_url, link_url))

    async def page_and_known(link_url, known):
        return ((await _local_page(link_url)
                 if is_local_url(link_url) else
                 await fetch.perform(link_url, known, instance_key.signer(), _config["max_bytes"])),
                known)

    async def state_page_and_known(page, known):
        return page, known, _state_of(page, known, [profile_url, *await (await storage()).profiles_of(actor_url)])

    page, known, state = await state_page_and_known(*(await page_and_known(*(await f_known(actor_url, link_url)))))

    if state is not None:
        await _publish_result(actor_url, profile_url, link_url, state, page, known, now)

    await resolved(process_verb(page),
                   actor_url,
                   link_url,
                   cycle,
                   attempt,
                   next_due_at(page, known, now, attempt, first_attempt_at))


async def step(key, queue) -> float | None:
    actor_url, link_url = key

    async def claim_and_check(profile_url, claim, now, cycle, attempt):
        if await resolved("attempting", actor_url, link_url, cycle, attempt):
            await check(actor_url, profile_url, link_url, now, cycle, attempt, started_at(claim, cycle, now))

    async def due(profile_url, claim, now, round_):
        if round_ is not None:
            await claim_and_check(profile_url, claim, now, *round_)

    async def visit(profile_url, claim, now):
        await due(profile_url, claim, now, next_round(claim, now))

    profile_url = None
    while not queue.empty():
        profile_url = queue.get_nowait()

    if profile_url is not None:
        await visit(profile_url, await (await storage()).claim_of(actor_url, link_url), datetime.now(timezone.utc))

    return None

