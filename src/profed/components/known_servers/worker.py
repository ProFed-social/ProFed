# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime
from profed.core.message_bus import message_bus
from profed.federation.refresh import carried, next_look_at
from profed.federation.rounds import Outcome, given_up, make_rounds
from profed.topics.known_server_resolution_topic import resolution_id
from . import fetch
from .config import cfg
from .storage import storage


async def publish(event_type: str, host: str, payload: dict) -> None:
    async with message_bus().topic("known_servers").publish() as emit:
        await emit(event_type=event_type, object_id=host, payload=payload)


async def resolved(state: str, host: str, payload: dict) -> bool:
    async with message_bus().topic("known_server_resolution").publish() as emit:
        return (await emit(event_type=state,
                           object_id=host,
                           payload=payload,
                           message_id=resolution_id(host, payload["cycle"], payload["attempt"], state))) is not None


async def look(turn: dict, now: datetime) -> Outcome:
    def is_lost(info: fetch.NodeInfo) -> bool:
        return info.state == "failed" and given_up(turn, now, cfg)

    async def reported(info: fetch.NodeInfo, known: dict | None) -> Outcome:
        if info.state == "read":
            await publish("updated",
                          turn["host"],
                          {**carried(info, known, now),
                           "software": info.software,
                           "features": info.features})
        elif is_lost(info):
            await publish("lost", turn["host"], {})

        return Outcome(info.state,
                       now + cfg["min_wait"] if is_lost(info) else next_look_at(info, known, now, cfg),
                       info.retry_after)

    async def looked(known: dict | None) -> Outcome:
        return await reported(await fetch.perform(turn["host"], known), known)

    return await looked(await (await storage()).check_of(turn["host"]))


step, workers, submit_due = make_rounds("known_servers", cfg, storage, resolved, look)

