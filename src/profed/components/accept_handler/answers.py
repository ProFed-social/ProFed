# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import logging
from typing import Optional

from pydantic import ValidationError

from profed.core.message_bus import message_bus
from profed.core.message_bus.source_key import source_key
from profed.identity import actor_url_from_username
from profed.models.activity_pub import Activity
from profed.models.activity_pub.audience import id_of

from . import storage


logger = logging.getLogger(__name__)


def follow_of(event_type: str, object_id: str, payload: dict) -> Optional[tuple[str, str]]:
    def between(follower: str, answer: Activity) -> Optional[tuple[str, str]]:
        return ((follower, answer.actor)
                if isinstance(answer.object, dict) and id_of(answer.object.get("actor")) == follower else
                None)

    try:
        return between(actor_url_from_username(payload["username"]),
                       Activity.model_validate({"id": object_id, "type": event_type, **payload["activity"]}))
    except ValidationError as error:
        logger.warning("accept_handler: ignoring invalid %s %s: %s", event_type, object_id, error)
        return None


async def related(event_type: str, follower: str, following: str, sequence_id: int) -> None:
    async with message_bus().topic("followers").publish() as publish:
        await publish(event_type=event_type,
                      object_id=f"{follower}|{following}",
                      payload={},
                      message_id=source_key("incoming_activities").message_id(sequence_id))


async def rejected(follower: str, following: str, sequence_id: int) -> None:
    await related("rejected", follower, following, sequence_id)


async def settled(follower: str, following: str) -> None:
    sequence_id = await (await storage.storage()).answer(follower, following)

    if sequence_id is not None:
        await related("accepted", follower, following, sequence_id)

