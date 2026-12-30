# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import logging
import uuid
from datetime import datetime

from profed.core.message_bus import message_bus
from profed.models.activity_pub import UpdateActivity
from profed.models.activity_pub.vocabulary import public_collection
from profed.topics.known_servers_topic import host_of

from .storage import storage


logger = logging.getLogger(__name__)


def knock_id(actor_url: str, now: datetime) -> uuid.UUID:
    return uuid.uuid5(uuid.NAMESPACE_URL, f"remote_outboxes#knock#{host_of(actor_url)}#{now.date().isoformat()}")


async def knock(actor_url: str, usernames: list[str], now: datetime) -> None:
    def complete(activity: UpdateActivity) -> dict:
        return {"id": activity.id, "type": activity.type, **activity.as_event_payload()}

    async def send(username: str, activity: dict) -> None:
        async with message_bus().topic("deliveries").publish() as publish:
            await publish(event_type="queued",
                          object_id=f"{activity['id']}|{actor_url}",
                          payload={"username": username, "activity": activity},
                          message_id=knock_id(actor_url, now))

    def update_of(document: dict) -> UpdateActivity:
        return UpdateActivity(id=f"{document['id']}#update/{knock_id(actor_url, now)}",
                              actor=document["id"],
                              to=[public_collection()],
                              object=document)

    known = await (await storage()).profile_of_one(usernames)

    if known is not None:
        logger.info("remote_outboxes: telling %s that we are back", host_of(actor_url))
        await send(known["username"], complete(update_of(known["document"])))

