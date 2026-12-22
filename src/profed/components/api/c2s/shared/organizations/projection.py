# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from profed.core.persistence.projections import build_projection
from profed.topics import organizations
from profed.util import noop

from . import storage


async def init(config: dict) -> None:
    await storage.init(config)


async def schema() -> None:
    await (await storage.storage()).ensure_schema()


async def founded(object_id: str, payload: dict) -> None:
    await (await storage.storage()).founded(object_id,
                                            payload["handle"],
                                            payload["owner"],
                                            {"name": payload["name"]} if "name" in payload else {})


async def profile_edited(object_id: str, payload: dict) -> None:
    await (await storage.storage()).edited(object_id, payload["profile"])


async def image_scaled(object_id: str, payload: dict) -> None:
    await (await storage.storage()).scaled(object_id, payload["media_id"], payload["variants"])


async def role_granted(object_id: str, payload: dict) -> None:
    await (await storage.storage()).granted(object_id, payload["user"], payload["role"])


async def role_revoked(object_id: str, payload: dict) -> None:
    await (await storage.storage()).revoked(object_id, payload["user"], payload["role"])


async def transfer_offered(object_id: str, payload: dict) -> None:
    await (await storage.storage()).offered(object_id, payload["offer"], payload["to"]["user"], payload["by"])


async def transfer_closed(object_id: str, payload: dict) -> None:
    await (await storage.storage()).closed(object_id, payload["offer"])


async def transfer_accepted(object_id: str, payload: dict) -> None:
    await (await storage.storage()).accepted(object_id, payload["offer"])


async def admin_configured(object_id: str, payload: dict) -> None:
    await (await storage.storage()).configured(object_id, payload["admin"])


async def deleted(object_id: str, payload: dict) -> None:
    await (await storage.storage()).deleted(object_id)


handle_events, rebuild, _ = build_projection(topic=organizations,
                                             init=schema,
                                             on_snapshot_item=noop,
                                             on_message_type={"founded": founded,
                                                              "profile_edited": profile_edited,
                                                              "image_scaled": image_scaled,
                                                              "role_granted": role_granted,
                                                              "role_revoked": role_revoked,
                                                              "transfer_offered": transfer_offered,
                                                              "transfer_withdrawn": transfer_closed,
                                                              "transfer_declined": transfer_closed,
                                                              "transfer_accepted": transfer_accepted,
                                                              "admin_configured": admin_configured,
                                                              "deleted": deleted})

