# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from profed.handles import moderation_handle


async def ownership(store, username: str, organization: dict) -> bool:
    async def through(owner: dict | None) -> bool:
        return owner is not None and (owner["owner_user"] == username or
                                      "manager" in await store.roles_in(username, owner["id"]))

    return (organization["owner_user"] == username or
            (organization["owner_organization"] is not None and
             await through(await store.organization(organization["owner_organization"]))))


async def authority(store, username: str, organization: dict) -> bool:
    return ("manager" in await store.roles_in(username, organization["id"]) or
            await ownership(store, username, organization))


async def moderation(store, username: str) -> bool:
    async def moderates(moderators: dict | None) -> bool:
        return moderators is not None and (moderators["owner_user"] == username or
                                           "member" in await store.roles_in(username, moderators["id"]))

    return await moderates(await store.by_handle(moderation_handle()))


async def disposal(store, username: str, organization: dict) -> bool:
    return await ownership(store, username, organization) or await moderation(store, username)

