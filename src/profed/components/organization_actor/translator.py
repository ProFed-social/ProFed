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


def affected(organization: str, sequence_id: int) -> UUID:
    return source_key(f"organizations|affected|{organization}").message_id(sequence_id)


async def documented(organization: dict) -> dict:
    def document(relatives: dict) -> dict:
        return Organization.from_profile(organization["id"],
                                         organization["handle"],
                                         organization["profile"],
                                         organization["public_key_pem"],
                                         organization["published"],
                                         relatives["parent"],
                                         tuple(relatives["children"])).model_dump(by_alias=True, exclude_none=True)

    return document(await (await storage.storage()).relatives(organization["id"]))


async def described(event_type: str, organization_id: str, payload: dict, message_id: UUID) -> None:
    async with message_bus().topic("organization_actors").publish() as publish:
        await publish(event_type=event_type, object_id=organization_id, payload=payload, message_id=message_id)


async def all_described(changed: list[dict], sequence_id: int) -> None:
    for organization in changed:
        await described("updated",
                        organization["id"],
                        await documented(organization),
                        affected(organization["id"], sequence_id))


async def parent_described(parent: Optional[str], sequence_id: int) -> None:
    organization = await (await storage.storage()).organization(parent) if parent is not None else None

    await all_described([organization] if organization is not None else [], sequence_id)


async def founded(object_id: str, payload: dict, emitted_at: datetime, sequence_id: int) -> None:
    def submitted() -> dict:
        return {"id": object_id,
                "segment": payload["segment"],
                "profile": {"name": payload["name"]} if "name" in payload else {},
                "public_key_pem": payload["public_key_pem"],
                "published": emitted_at.isoformat(),
                "owner_organization": payload["owner"].get("organization")}

    organization = await (await storage.storage()).founded(submitted())

    if organization is not None:
        await described("created", organization["id"], await documented(organization), own(sequence_id))
        await parent_described(organization["owner_organization"], sequence_id)


async def renamed(object_id: str, payload: dict, emitted_at: datetime, sequence_id: int) -> None:
    await all_described(await (await storage.storage()).renamed(object_id, payload.get("parent"), payload["segment"]),
                        sequence_id)


async def transfer_offered(object_id: str, payload: dict, emitted_at: datetime, sequence_id: int) -> None:
    await (await storage.storage()).offered(object_id, payload["offer"], payload["to"], payload["by"])


async def transfer_closed(object_id: str, payload: dict, emitted_at: datetime, sequence_id: int) -> None:
    await (await storage.storage()).closed(object_id, payload["offer"])


async def transfer_accepted(object_id: str, payload: dict, emitted_at: datetime, sequence_id: int) -> None:
    moved = await (await storage.storage()).accepted(object_id, payload["offer"], payload.get("segment"))

    if moved is not None and "segment" in payload:
        await all_described(moved["organizations"], sequence_id)
        await parent_described(payload["to"].get("organization"), sequence_id)
        await parent_described(moved["former"], sequence_id)


async def admin_configured(object_id: str, payload: dict, emitted_at: datetime, sequence_id: int) -> None:
    await (await storage.storage()).configured(object_id, payload["admin"])


async def profile_edited(object_id: str, payload: dict, emitted_at: datetime, sequence_id: int) -> None:
    organization = await (await storage.storage()).edited(object_id, payload["profile"])

    if organization is not None:
        await described("updated", organization["id"], await documented(organization), own(sequence_id))


async def image_scaled(object_id: str, payload: dict, emitted_at: datetime, sequence_id: int) -> None:
    organization = await (await storage.storage()).scaled(object_id, payload["media_id"], payload["variants"])

    if organization is not None:
        await described("updated", organization["id"], await documented(organization), own(sequence_id))


async def deleted(object_id: str, payload: dict, emitted_at: datetime, sequence_id: int) -> None:
    for organization in await (await storage.storage()).deleted(object_id):
        await described("deleted", organization["id"], {}, affected(organization["id"], sequence_id))
        await parent_described(organization["owner_organization"], sequence_id)


handle_events, rebuild, reset_last_seen = build_projection(topic=organizations,
                                                           init=schema,
                                                           on_snapshot_item=noted,
                                                           on_message_type={"founded": founded,
                                                                            "renamed": renamed,
                                                                            "profile_edited": profile_edited,
                                                                            "image_scaled": image_scaled,
                                                                            "transfer_offered": transfer_offered,
                                                                            "transfer_withdrawn": transfer_closed,
                                                                            "transfer_declined": transfer_closed,
                                                                            "transfer_accepted": transfer_accepted,
                                                                            "admin_configured": admin_configured,
                                                                            "deleted": deleted},
                                                           event_handler_signature=with_emitted_at & with_sequence_id)

