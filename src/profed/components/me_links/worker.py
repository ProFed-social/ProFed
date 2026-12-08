# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import logging
import hashlib
from datetime import datetime, timezone
from profed.core.message_bus import message_bus
from profed.core.workers import KeyedWorkers
from profed.identity import is_local_url
from profed.topics.me_link_resolution_topic import claim_id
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


async def claimed(actor_url: str, link_url: str, cycle: int, attempt: int) -> bool:
    async with message_bus().topic("me_link_resolution").publish() as emit:
        return (await emit(event_type="claimed",
                           object_id=link_id(actor_url, link_url),
                           payload={"cycle": cycle, "attempt": attempt},
                           message_id=claim_id(actor_url, link_url, cycle, attempt))) is not None


def next_attempt(claim: dict | None, cycle: int, now: datetime) -> int | None:
    return (0
            if claim is None or claim["cycle"] < cycle else
            None
            if claim["cycle"] > cycle or claim["claimed_at"] + _config["claim_timeout"] > now else
            claim["attempt"] + 1)


def _stable_since(page, known: dict | None, now: datetime) -> datetime:
    def stable(known, now, unchanged, same_body):
        return known["stable_since"] if (unchanged or same_body) else now

    return stable(known,
                  now,
                  unchanged=(known is not None and page.etag is not None and page.etag == known.get("etag")),
                  same_body=(known is not None and
                             page.content_hash is not None and
                             page.content_hash == known.get("content_hash")))


async def _publish_result(actor_url, profile_url, link_url, state, page, known, now, cycle) -> None:
    await publish(state,
                  actor_url,
                  link_url,
                  {"profile_url": profile_url,
                   "cycle": cycle,
                   "checked_at": now.isoformat(),
                   "stable_since": (known["stable_since"]
                                    if page.state == "unchanged" else
                                    _stable_since(page, known, now)).isoformat(),
                   "last_modified": page.last_modified or (known or {}).get("last_modified"),
                   "etag": page.etag or (known or {}).get("etag"),
                   "content_hash": page.content_hash or (known or {}).get("content_hash")})


def _state_of(page, known, profile_url: str) -> str | None:
    return (None
            if page.state == "failed" else
            "gone"
            if page.state == "gone" else
            (known or {}).get("state", "unverified")
            if page.state == "unchanged" else
            "verified"
            if fetch.points_back(page.links, profile_url) else
            "unverified")


async def _local_page(link_url: str) -> fetch.Page:
    def fetch_page(link_url, links):
        return fetch.Page("read", links, content_hash=hashlib.sha256("\n".join(links).encode()).hexdigest())

    return fetch_page(link_url, links=sorted(await (await storage()).links_from_profile(link_url)))


async def check(actor_url: str, profile_url: str, link_url: str, now: datetime, cycle: int) -> bool:
    async def f_known(actor_url, link_url):
        return link_url, (await (await storage()).verification(actor_url, link_url))

    async def page_and_known(link_url, known):
        return ((await _local_page(link_url)
                 if is_local_url(link_url) else
                 await fetch.perform(link_url, known, instance_key.signer(), _config["max_bytes"])),
                known)

    async def state_page_and_known(page, known, profile_url):
        return page, known, _state_of(page, known, profile_url)

    page, known, state = await state_page_and_known(*(await page_and_known(*(await f_known(actor_url, link_url)))),
                                                    profile_url)

    if state is None:
        return False

    await _publish_result(actor_url, profile_url, link_url, state, page, known, now, cycle)
    return True


async def step(key, queue) -> float | None:
    actor_url, link_url = key

    async def attempted(profile_url, now, cycle, attempt):
        return (True
                if attempt is None or not await claimed(actor_url, link_url, cycle, attempt) else
                await check(actor_url, profile_url, link_url, now, cycle))

    async def claim_for(profile_url, known, now, cycle):
        return await attempted(profile_url,
                               now,
                               cycle,
                               next_attempt(await (await storage()).claim_of(actor_url, link_url), cycle, now))

    profile_url = None
    while not queue.empty():
        profile_url = queue.get_nowait()

    known = await (await storage()).verification(actor_url, link_url)
    now = datetime.now(timezone.utc)
    if profile_url is None or (known is not None and known["next_due_at"] > now):
        return None

    return (None
            if await claim_for(profile_url, known, now, 0 if known is None else known["cycle"] + 1) else
            float(_config.get("retry_wait", 300)))

