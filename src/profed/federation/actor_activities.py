# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from uuid import UUID

from profed.core.message_bus import message_bus
from profed.core.message_bus.source_key import source_key
from profed.core.persistence.projections import build_projection, with_sequence_id
from profed.identity import actor_url_from_username
from profed.models.activity_pub import Activity, CreateActivity, DeleteActivity, UpdateActivity
from profed.models.activity_pub.vocabulary import public_collection
from profed.util import noop


def actor_activities(topic: dict) -> tuple:
    def message_id(sequence_id: int) -> UUID:
        return source_key(topic["name"]).message_id(sequence_id)

    async def emitted(username: str, activity: Activity, sequence_id: int) -> None:
        async with message_bus().topic("raw_activities").publish() as publish:
            await publish(event_type=activity.type,
                          object_id=activity.id,
                          payload={"username": username, "activity": activity.as_event_payload()},
                          message_id=message_id(sequence_id))

    async def created(object_id: str, payload: dict, sequence_id: int) -> None:
        await emitted(object_id,
                      CreateActivity(id=f"{payload['id']}#create", actor=payload["id"], object=payload),
                      sequence_id)

    async def updated(object_id: str, payload: dict, sequence_id: int) -> None:
        await emitted(object_id,
                      UpdateActivity(id=f"{payload['id']}#update/{message_id(sequence_id)}",
                                     actor=payload["id"],
                                     to=[public_collection()],
                                     object=payload),
                      sequence_id)

    async def deleted(object_id: str, payload: dict, sequence_id: int) -> None:
        actor_url = actor_url_from_username(object_id)
        await emitted(object_id,
                      DeleteActivity(id=f"{actor_url}#delete",
                                     actor=actor_url,
                                     to=[public_collection()],
                                     object=actor_url),
                      sequence_id)

    return build_projection(topic=topic,
                            init=noop,
                            on_snapshot_item=noop,
                            on_message_type={"created": created, "updated": updated, "deleted": deleted},
                            event_handler_signature=with_sequence_id)

