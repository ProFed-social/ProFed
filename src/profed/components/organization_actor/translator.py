# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime
from typing import Optional
from uuid import UUID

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


def own(sequence_id: int) -> UUID:
    return source_key("organizations").message_id(sequence_id)


def parental(sequence_id: int) -> UUID:
    return source_key("organizations|parent").message_id(sequence_id)


async def documented(organization: dict) -> dict:
    def document(relatives: dict) -> dict:
        return Organization.from_profile(organization["handle"],
                                         organization["profile"],
                                         organization["public_key_pem"],
                                         organization["published"],
                                         relatives["parent"],
                                         tuple(relatives["children"])).model_dump(by_alias=True, exclude_none=True)

    return document(await (await storage.storage()).relatives(organization["id"]))


async def described(event_type: str, handle: str, payload: dict, message_id: UUID) -> None:
    async with message_bus().topic("organization_actors").publish() as publish:
        await publish(event_type=event_type, object_id=handle, payload=payload, message_id=message_id)


async def parent_described(parent: Optional[str], sequence_id: int) -> None:
    organization = await (await storage.storage()).organization(parent) if parent is not None else None

    if organization is not None:
        await described("updated", organization["handle"], await documented(organization), parental(sequence_id))


async def founded(object_id: str, payload: dict, emitted_at: datetime, sequence_id: int) -> None:
    organization = {"id": object_id,
                    "handle": payload["handle"],
                    "profile": {"name": payload["name"]} if "name" in payload else {},
                    "public_key_pem": payload["public_key_pem"],
                    "published": emitted_at.isoformat(),
                    "parent": payload["owner"].get("organization")}

    await (await storage.storage()).founded(organization)
    await described("created", organization["handle"], await documented(organization), own(sequence_id))
    await parent_described(organization["parent"], sequence_id)


async def profile_edited(object_id: str, payload: dict, emitted_at: datetime, sequence_id: int) -> None:
    organization = await (await storage.storage()).edited(object_id, payload["profile"])

    if organization is not None:
        await described("updated", organization["handle"], await documented(organization), own(sequence_id))


async def image_scaled(object_id: str, payload: dict, emitted_at: datetime, sequence_id: int) -> None:
    organization = await (await storage.storage()).scaled(object_id, payload["media_id"], payload["variants"])

    if organization is not None:
        await described("updated", organization["handle"], await documented(organization), own(sequence_id))


async def deleted(object_id: str, payload: dict, emitted_at: datetime, sequence_id: int) -> None:
    organization = await (await storage.storage()).deleted(object_id)

    if organization is not None:
        await described("deleted", organization["handle"], {}, own(sequence_id))
        await parent_described(organization["parent"], sequence_id)


handle_events, rebuild, reset_last_seen = build_projection(topic=organizations,
                                                           init=schema,
                                                           on_snapshot_item=noted,
                                                           on_message_type={"founded": founded,
                                                                            "profile_edited": profile_edited,
                                                                            "image_scaled": image_scaled,
                                                                            "deleted": deleted},
                                                           event_handler_signature=with_emitted_at & with_sequence_id)

