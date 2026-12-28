# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import hashlib
import logging
import uuid
from datetime import datetime
from profed.core.message_bus import message_bus
from profed.federation import pages
from profed.federation.refresh import next_look_at, stable_since
from profed.federation.rounds import Outcome, make_rounds
from profed.http.client import HttpClient
from profed.http.documents import document_of
from profed.topics.incoming_activities_topic import canonical_incoming, publish_incoming
from profed.topics.reactions_resolution_topic import resolution_id
from . import fetch
from .config import cfg
from .storage import storage


logger = logging.getLogger(__name__)


def message_id_of(reaction_url: str) -> uuid.UUID:
    return uuid.uuid5(uuid.NAMESPACE_URL, reaction_url)


def digest_of(reaction_urls: list) -> str:
    return hashlib.sha256("\n".join(sorted(reaction_urls)).encode()).hexdigest()


async def resolved(state: str, object_url: str, payload: dict) -> bool:
    async with message_bus().topic("reactions_resolution").publish() as emit:
        return (await emit(event_type=state,
                           object_id=object_url,
                           payload={"object_url": object_url, **payload},
                           message_id=resolution_id(object_url,
                                                    payload["cycle"],
                                                    payload["attempt"],
                                                    state))) is not None


async def document_at(url: str) -> tuple:
    response = await HttpClient().get(url, headers={"Accept": "application/activity+json"}, raise_for_status=False)

    try:
        document = document_of(response) if response.is_success else {}
        return fetch.classify(response), document if isinstance(document, dict) else {}, fetch.retry_hint(response)
    except ValueError as error:
        logger.warning("could not read the collection %s: %s", url, error)
        return "failed", {}, None


async def hand_on(reaction: dict) -> None:
    event_type, reaction_id, canonical = canonical_incoming(reaction)
    await publish_incoming(event_type, reaction_id, "", canonical, message_id_of(reaction_id))


async def read(object_url: str, collection_url: str) -> fetch.Reading:
    state, collection, asked = await document_at(collection_url)

    if state != "succeeded":
        return fetch.Reading(state, retry_after=asked)

    items, following = pages.start_of(collection)
    total = pages.total_of(collection)
    seen = 0
    read_pages = 0
    urls: list = []

    while True:
        for reaction in fetch.reactions_of(items, object_url):
            urls.append(reaction["id"])
            await hand_on(reaction)
        seen += len(items)
        read_pages += 1

        if following is None or pages.enough(seen, read_pages, total, cfg["max_pages"]):
            return fetch.Reading("read", seen, digest_of(urls))

        state, document, asked = await document_at(following)

        if state != "succeeded":
            return fetch.Reading("failed", seen, retry_after=asked)

        items, following = pages.page_of(document)


async def look(turn: dict, now: datetime) -> Outcome:
    async def reading() -> fetch.Reading:
        try:
            return await read(turn["object_url"], turn["collection_url"])
        except Exception:
            logger.warning("reaction_collections: could not read the reactions of %s",
                           turn["object_url"],
                           exc_info=True)
            return fetch.Reading("failed")

    def reported(seen: fetch.Reading, known: dict | None) -> Outcome:
        logger.info("reaction_collections: read %d entries for %s and got %s",
                    seen.entries,
                    turn["object_url"],
                    seen.state)

        return Outcome(seen.state,
                       None if seen.state == "tombstone" else next_look_at(seen, known, now, cfg),
                       seen.retry_after,
                       {"stable_since": stable_since(seen, known, now).isoformat(),
                        "content_hash": seen.content_hash or (known or {}).get("content_hash")})

    return reported(await reading(), await (await storage()).reading_of(turn["object_url"]))


step, workers, submit_due = make_rounds("reaction_collections", cfg, storage, resolved, look)

