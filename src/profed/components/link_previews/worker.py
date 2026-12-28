# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime
from profed.core.message_bus import message_bus
from profed.federation.refresh import carried, next_look_at
from profed.federation.rounds import Outcome, make_rounds
from profed.topics.link_preview_resolution_topic import resolution_id
from . import fetch
from .config import cfg
from .storage import storage


async def publish(event_type: str, link_url: str, payload: dict) -> None:
    async with message_bus().topic("link_previews").publish() as emit:
        await emit(event_type=event_type, object_id=link_url, payload=payload)


async def resolved(state: str, link_url: str, payload: dict) -> bool:
    async with message_bus().topic("link_preview_resolution").publish() as emit:
        return (await emit(event_type=state,
                           object_id=link_url,
                           payload=payload,
                           message_id=resolution_id(link_url, payload["cycle"], payload["attempt"], state))) is not None


def content_verb(result: fetch.Fetched) -> str | None:
    return ("gone"
            if result.state in ("not_found", "tombstone") else
            None
            if result.state in ("failed", "unchanged") else
            "fetched"
            if result.card is not None else
            "absent")


async def look(turn: dict, now: datetime) -> Outcome:
    async def reported(result: fetch.Fetched, verb: str | None, known: dict | None) -> Outcome:
        if verb is not None:
            await publish(verb, turn["link_url"], {**carried(result, known, now), "card": result.card})

        return Outcome(result.state,
                       now + cfg["absent_wait"]
                       if result.state == "failed" or verb in ("absent", "gone") else
                       next_look_at(result, known, now, cfg),
                       result.retry_after)

    async def looked(known: dict | None) -> Outcome:
        result = await fetch.perform(turn["link_url"], known)

        return await reported(result, content_verb(result), known)

    return await looked(await (await storage()).preview_of(turn["link_url"]))


step, workers, submit_due = make_rounds("link_previews", cfg, storage, resolved, look)

