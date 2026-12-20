# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from typing import Optional

from profed.components.api.c2s.shared.actors import storage as actors
from profed.components.api.c2s.shared.organizations.acting import identities
from profed.models.mastodon import Account, placeholder_avatar


def choice_key(choice: str) -> str:
    return f"api:oauth:choice:{choice}"


def choice_page() -> str:
    return "/sign-in-as"


def presented(identity: str, handle: str, name: Optional[str], payload: Optional[dict]) -> dict:
    def shown(account: dict) -> dict:
        return {"identity": identity,
                "name": account.get("display_name") or name or handle,
                "handle": account.get("acct") or handle,
                "avatar": account.get("avatar") or placeholder_avatar()}

    return shown(Account.model_validate(payload).model_dump(mode="json") if payload is not None else {})


async def offered(username: str) -> list[dict]:
    store = await actors.storage()
    return [presented("person", username, None, await store.fetch(username)),
            *[presented(organization["id"],
                        organization["handle"],
                        organization["profile"].get("name"),
                        await store.fetch(organization["handle"]))
              for organization in await identities(username)]]

