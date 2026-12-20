# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from typing import Optional

from . import storage


async def membership(store, person: str, organization: dict) -> bool:
    return organization["owner_user"] == person or "member" in await store.roles_in(person, organization["id"])


async def acting(person: str, organization_id: str) -> Optional[dict]:
    async def permitted(store, organization: Optional[dict]) -> Optional[dict]:
        return organization if organization is not None and await membership(store, person, organization) else None

    store = await storage.storage()
    return await permitted(store, await store.organization(organization_id))


async def identities(person: str) -> list[dict]:
    return [organization
            for organization in await (await storage.storage()).mine(person)
            if organization["owner"] or "member" in organization["roles"]]

