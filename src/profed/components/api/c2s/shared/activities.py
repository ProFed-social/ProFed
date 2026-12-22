# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from profed.core.message_bus import message_bus
from profed.models.activity_pub import ActivityStreamsObject
from profed.components.api.c2s.shared.auth import recorded_person


async def publish_raw_activity(event_type: str, object_id: str, claims: dict, activity: dict) -> None:
    async with message_bus().topic("raw_activities").publish() as publish:
        await publish(event_type=event_type,
                      object_id=object_id,
                      payload={"username": claims["preferred_username"],
                               **recorded_person(claims),
                               "activity": activity})


async def publish_activity(claims: dict, activity: ActivityStreamsObject) -> None:
    await publish_raw_activity(activity.type, activity.id, claims, activity.as_event_payload())

