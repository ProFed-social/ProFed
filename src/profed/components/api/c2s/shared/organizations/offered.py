# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from typing import Optional

from profed.components.api.c2s.shared.actors import storage as actors
from profed.models.mastodon import Account, placeholder_avatar

from .acting import identities


def shown_account(payload: Optional[dict]) -> dict:
    return Account.model_validate(payload).model_dump(mode="json") if payload is not None else {}


def avatar_of(account: dict) -> str:
    return account.get("avatar") or placeholder_avatar()


async def pictured(username: str) -> dict:
    return shown_account(await (await actors.storage()).fetch(username))


def face_of(handle: str, name: Optional[str], account: dict) -> dict:
    return {"name": account.get("display_name") or name or handle, "avatar": avatar_of(account)}


async def face(username: str, handle: str, name: Optional[str] = None) -> dict:
    return face_of(handle, name, await pictured(username))


def presented(identity: str, handle: str, name: Optional[str], account: dict) -> dict:
    return {"identity": identity, "handle": account.get("acct") or handle, **face_of(handle, name, account)}


async def offered(username: str) -> list[dict]:
    return [presented("person", username, None, await pictured(username)),
            *[presented(organization["id"],
                        organization["handle"],
                        organization["profile"].get("name"),
                        await pictured(organization["id"]))
              for organization in await identities(username)]]

