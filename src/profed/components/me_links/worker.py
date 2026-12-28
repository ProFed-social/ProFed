# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import hashlib
from datetime import datetime
from profed.core.message_bus import message_bus
from profed.federation.refresh import carried, next_look_at
from profed.federation.rounds import Outcome, make_rounds
from profed.identity import is_local_url
from profed.topics.me_link_resolution_topic import resolution_id
from profed.topics.me_links_topic import link_id, link_parts
from . import fetch, instance_key
from .config import cfg
from .storage import storage


async def publish(event_type: str, actor_url: str, link_url: str, payload: dict) -> None:
    async with message_bus().topic("me_links").publish() as emit:
        await emit(event_type=event_type, object_id=link_id(actor_url, link_url), payload=payload)


async def resolved(state: str, object_id: str, payload: dict) -> bool:
    async with message_bus().topic("me_link_resolution").publish() as emit:
        return (await emit(event_type=state,
                           object_id=object_id,
                           payload=payload,
                           message_id=resolution_id(*link_parts(object_id),
                                                    payload["cycle"],
                                                    payload["attempt"],
                                                    state))) is not None


def state_of(page: fetch.Page, profile_urls: list[str]) -> str | None:
    return (None
            if page.state in ("failed", "unchanged") else
            "gone"
            if page.state in ("not_found", "tombstone") else
            "verified"
            if any(fetch.points_back(page.links, profile_url) for profile_url in profile_urls) else
            "unverified")


async def local_page(link_url: str) -> fetch.Page:
    def page(links: list[str]) -> fetch.Page:
        return fetch.Page("read", links, content_hash=hashlib.sha256("\n".join(links).encode()).hexdigest())

    return page(sorted(await (await storage()).links_from_profile(link_url)))


async def look(turn: dict, now: datetime) -> Outcome:
    async def page_of(known: dict | None) -> fetch.Page:
        return (await local_page(turn["link_url"])
                if is_local_url(turn["link_url"]) else
                await fetch.perform(turn["link_url"], known, instance_key.signer(), cfg["max_bytes"]))

    async def reported(page: fetch.Page, state: str | None, known: dict | None) -> Outcome:
        if state is not None:
            await publish(state,
                          turn["actor_url"],
                          turn["link_url"],
                          {**carried(page, known, now), "profile_url": turn["profile_url"]})

        return Outcome(page.state, next_look_at(page, known, now, cfg), page.retry_after)

    async def judged(page: fetch.Page, known: dict | None) -> Outcome:
        return await reported(page,
                              state_of(page,
                                       [turn["profile_url"],
                                        *await (await storage()).profiles_of(turn["actor_url"])]),
                              known)

    async def looked(known: dict | None) -> Outcome:
        return await judged(await page_of(known), known)

    return await looked(await (await storage()).verification(turn["actor_url"], turn["link_url"]))


step, workers, submit_due = make_rounds("me_links", cfg, storage, resolved, look)

