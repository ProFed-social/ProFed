# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from profed.administration import admin_username
from profed.components.api.c2s.shared.actors import storage as actors
from profed.components.api.c2s.shared.organizations import storage
from profed.components.api.c2s.v1.accounts.credentials import profile as credentials
from profed.core.message_bus import message_bus
from profed.handles import moderation_handle, new_organization_id, segments_of
from profed.http.signatures import generate_key_pair
from profed.identity import domain
from profed.topics.organizations_topic import naming


def admin_profile() -> dict:
    return {"display_name": f"{domain()} ProFed Administrator",
            "note": f"Administrator account at {domain()}",
            "fields": [{"name": "Server", "value": f"https://{domain()}/"}]}


async def admin_created(admin: str) -> None:
    [(event_type, payload)] = credentials.events(admin_profile(), None, admin)

    async with message_bus().topic("users").publish() as publish:
        await publish(event_type=event_type, object_id=admin, payload=payload, message_id=credentials.creation(admin))


async def moderators_founded(admin: str) -> None:
    [segment] = segments_of(moderation_handle())

    def payload(keys: tuple[str, str]) -> dict:
        return {"by": admin,
                "segment": segment,
                "owner": {"user": admin},
                "name": f"{domain()} Moderation",
                "public_key_pem": keys[0],
                "private_key_pem": keys[1]}

    async with message_bus().topic("organizations").publish() as publish:
        await publish(event_type="founded",
                      object_id=new_organization_id(),
                      payload=payload(generate_key_pair()),
                      message_id=naming(segment))


async def admin_configured(moderators: dict, admin: str) -> None:
    async with message_bus().topic("organizations").publish() as publish:
        await publish(event_type="admin_configured", object_id=moderators["id"], payload={"admin": admin})


async def established() -> None:
    admin = admin_username()

    if await (await actors.storage()).fetch(admin) is None:
        await admin_created(admin)

    moderators = await (await storage.storage()).by_handle(moderation_handle())

    if moderators is None:
        await moderators_founded(admin)
    elif moderators["owner_user"] != admin:
        await admin_configured(moderators, admin)

