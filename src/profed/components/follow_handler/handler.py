# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import logging

from pydantic import ValidationError

from profed.core.message_bus import message_bus
from profed.core.message_bus.source_key import source_key
from profed.core.persistence.projections import build_projection, with_event_type, with_sequence_id
from profed.identity import actor_url_from_username
from profed.models.activity_pub import AcceptActivity, FollowActivity, UndoFollowActivity
from profed.topics import incoming_activities
from profed.util import noop


logger = logging.getLogger(__name__)


async def related(event_type: str, follower: str, following: str, sequence_id: int) -> None:
    async with message_bus().topic("followers").publish() as publish:
        await publish(event_type=event_type,
                      object_id=f"{follower}|{following}",
                      payload={},
                      message_id=source_key("incoming_activities").message_id(sequence_id))


async def followed(event_type: str, object_id: str, payload: dict, sequence_id: int) -> None:
    try:
        follow = FollowActivity.model_validate({"id": object_id, "type": event_type, **payload["activity"]})
    except ValidationError as error:
        logger.warning("follow_handler: ignoring invalid Follow %s: %s", object_id, error)
        return

    local_actor_url = actor_url_from_username(payload["username"])
    accept = AcceptActivity(id=f"{follow.id}#accepts/",
                            actor=local_actor_url,
                            object={"id": follow.id,
                                    "type": follow.type,
                                    "actor": follow.actor,
                                    "object": follow.object})

    await related("accepted", follow.actor, local_actor_url, sequence_id)

    async with message_bus().topic("raw_activities").publish() as publish:
        await publish(event_type="Accept",
                      object_id=accept.id,
                      payload={"username": payload["username"], "activity": accept.as_event_payload()},
                      message_id=source_key("incoming_activities").message_id(sequence_id))


async def undone(event_type: str, object_id: str, payload: dict, sequence_id: int) -> None:
    try:
        undo = UndoFollowActivity.model_validate({"id": object_id, "type": event_type, **payload["activity"]})
    except ValidationError:
        return

    await related("deleted", undo.actor, actor_url_from_username(payload["username"]), sequence_id)


handle_incoming_activities, _, _ = build_projection(topic=incoming_activities,
                                                    init=noop,
                                                    on_snapshot_item=noop,
                                                    on_message_type={"Follow": followed, "Undo": undone},
                                                    event_handler_signature=with_event_type & with_sequence_id)

