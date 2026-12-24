# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime

from profed.core.persistence.projections import build_projection, with_emitted_at
from profed.topics import organizations
from profed.util import noop

from . import names, storage


async def init(config: dict) -> None:
    await storage.init(config)
    await names.init(config)


async def schema() -> None:
    await (await storage.storage()).ensure_schema()
    await (await names.storage()).ensure_schema()


async def founded(object_id: str, payload: dict, emitted_at: datetime) -> None:
    if await (await storage.storage()).founded(object_id,
                                               payload["segment"],
                                               payload["owner"],
                                               {"name": payload["name"]} if "name" in payload else {}):
        await (await names.storage()).claimed(object_id, payload["owner"].get("organization"), payload["segment"])


async def renamed(object_id: str, payload: dict, emitted_at: datetime) -> None:
    if await (await storage.storage()).renamed(object_id, payload.get("parent"), payload["segment"]):
        await (await names.storage()).exchanged(object_id, payload.get("parent"), payload["segment"], emitted_at)
    else:
        await (await names.storage()).wasted(payload.get("parent"), payload["segment"])


async def profile_edited(object_id: str, payload: dict, emitted_at: datetime) -> None:
    await (await storage.storage()).edited(object_id, payload["profile"])


async def image_scaled(object_id: str, payload: dict, emitted_at: datetime) -> None:
    await (await storage.storage()).scaled(object_id, payload["media_id"], payload["variants"])


async def role_granted(object_id: str, payload: dict, emitted_at: datetime) -> None:
    await (await storage.storage()).granted(object_id, payload["user"], payload["role"])


async def role_revoked(object_id: str, payload: dict, emitted_at: datetime) -> None:
    await (await storage.storage()).revoked(object_id, payload["user"], payload["role"])


async def transfer_offered(object_id: str, payload: dict, emitted_at: datetime) -> None:
    await (await storage.storage()).offered(object_id, payload["offer"], payload["to"], payload["by"])


async def transfer_closed(object_id: str, payload: dict, emitted_at: datetime) -> None:
    await (await storage.storage()).closed(object_id, payload["offer"])


async def transfer_accepted(object_id: str, payload: dict, emitted_at: datetime) -> None:
    moved = await (await storage.storage()).accepted(object_id, payload["offer"], payload.get("segment"))

    if "segment" in payload and moved is not None:
        await (await names.storage()).exchanged(object_id,
                                                payload["to"].get("organization"),
                                                payload["segment"],
                                                emitted_at)
    elif "segment" in payload:
        await (await names.storage()).wasted(payload["to"].get("organization"), payload["segment"])


async def admin_configured(object_id: str, payload: dict, emitted_at: datetime) -> None:
    await (await storage.storage()).configured(object_id, payload["admin"])


async def deleted(object_id: str, payload: dict, emitted_at: datetime) -> None:
    gone = await (await storage.storage()).deleted(object_id)
    await (await names.storage()).released([organization["id"] for organization in gone], emitted_at)


handle_events, rebuild, _ = build_projection(topic=organizations,
                                             init=schema,
                                             on_snapshot_item=noop,
                                             on_message_type={"founded": founded,
                                                              "renamed": renamed,
                                                              "profile_edited": profile_edited,
                                                              "image_scaled": image_scaled,
                                                              "role_granted": role_granted,
                                                              "role_revoked": role_revoked,
                                                              "transfer_offered": transfer_offered,
                                                              "transfer_withdrawn": transfer_closed,
                                                              "transfer_declined": transfer_closed,
                                                              "transfer_accepted": transfer_accepted,
                                                              "admin_configured": admin_configured,
                                                              "deleted": deleted},
                                             event_handler_signature=with_emitted_at)

