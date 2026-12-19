# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime

from profed.core.message_bus import message_bus
from profed.core.message_bus.source_key import source_key
from profed.core.persistence.projections import build_projection, with_emitted_at, with_sequence_id
from profed.models.activity_pub import Organization
from profed.topics import organizations

from . import storage


async def schema() -> None:
    await (await storage.storage()).ensure_schema()


async def noted(item: dict) -> None:
    return None


def document(organization: dict) -> dict:
    return Organization.from_profile(organization["handle"],
                                     organization["profile"],
                                     organization["public_key_pem"],
                                     organization["published"]).model_dump(by_alias=True, exclude_none=True)


async def described(event_type: str, handle: str, payload: dict, sequence_id: int) -> None:
    async with message_bus().topic("organization_actors").publish() as publish:
        await publish(event_type=event_type,
                      object_id=handle,
                      payload=payload,
                      message_id=source_key("organizations").message_id(sequence_id))


async def founded(object_id: str, payload: dict, emitted_at: datetime, sequence_id: int) -> None:
    organization = {"id": object_id,
                    "handle": payload["handle"],
                    "profile": {"name": payload["name"]} if "name" in payload else {},
                    "public_key_pem": payload["public_key_pem"],
                    "published": emitted_at.isoformat()}

    await (await storage.storage()).founded(organization)
    await described("created", organization["handle"], document(organization), sequence_id)


async def profile_edited(object_id: str, payload: dict, emitted_at: datetime, sequence_id: int) -> None:
    organization = await (await storage.storage()).edited(object_id, payload["profile"])

    if organization is not None:
        await described("updated", organization["handle"], document(organization), sequence_id)


async def deleted(object_id: str, payload: dict, emitted_at: datetime, sequence_id: int) -> None:
    organization = await (await storage.storage()).deleted(object_id)

    if organization is not None:
        await described("deleted", organization["handle"], {}, sequence_id)


handle_events, rebuild, reset_last_seen = build_projection(topic=organizations,
                                                           init=schema,
                                                           on_snapshot_item=noted,
                                                           on_message_type={"founded": founded,
                                                                            "profile_edited": profile_edited,
                                                                            "deleted": deleted},
                                                           event_handler_signature=with_emitted_at & with_sequence_id)

