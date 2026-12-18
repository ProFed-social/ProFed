# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later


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

