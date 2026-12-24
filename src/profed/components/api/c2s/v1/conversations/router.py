# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, Query

from profed.components.api.c2s.shared.auth import current_user
from profed.components.api.c2s.shared.conversations import storage as conversations
from profed.components.api.c2s.shared.known_accounts import storage as known_accounts
from profed.components.api.c2s.shared.pagination import cursor_in, only, paginated
from profed.components.api.c2s.shared.statuses import as_objects, service
from profed.identity import actor_url_from_username
from profed.models.mastodon import Account, Conversation, Status, placeholder_account


router = APIRouter()
active = False


def init(config: dict) -> None:
    global active
    active = True


@router.get("/conversations")
@paginated(convert=only("conversation"), cursor=cursor_in("cursor"))
async def get_conversations(claims: Annotated[dict, Depends(current_user)],
                            limit: int = Query(default=20, ge=1, le=40),
                            max_id: Optional[str] = Query(default=None)):
    viewer = actor_url_from_username(claims.get("preferred_username") or claims.get("sub"))

    async def accounts_of(actor_urls: list[str]) -> list[Account]:
        async def resolve(actor_url: str) -> Account:
            entry = await (await known_accounts.storage()).get_by_actor_url(actor_url)
            return Account.model_validate(entry["account"]) if entry else placeholder_account(actor_url)

        return await asyncio.gather(*map(resolve, actor_urls))

    async def posts(urls: list[str]) -> list[dict]:
        return await (await as_objects.storage()).rows_for_urls(urls, viewer)

    async def last_statuses(rows: list[dict]) -> dict[str, Status]:
        return {status.uri: status
                for status in await service.make_statuses(await posts([row["last_message"] for row in rows]), viewer)}

    async def listed(rows: list[dict], last: dict[str, Status]) -> list[dict]:
        return [{"cursor": row["cursor"],
                 "conversation": Conversation(id=str(row["id"]),
                                              accounts=await accounts_of(row["accounts"]),
                                              last_status=last.get(row["last_message"]))}
                for row in rows]

    async def shown(rows: list[dict]) -> list[dict]:
        return await listed(rows, await last_statuses(rows)) if rows else []

    return await shown(await (await conversations.storage()).conversations_of(viewer, limit, max_id))


@router.get("/conversations/{conversation_id}/messages")
@paginated()
async def conversation_messages(conversation_id: str,
                                claims: Annotated[dict, Depends(current_user)],
                                limit: int = Query(default=40, ge=1, le=80),
                                max_id: Optional[str] = Query(default=None)):
    async def seen_by(viewer: str) -> list[Status]:
        return await service.make_statuses(await (await conversations.storage()).messages_of(conversation_id,
                                                                                             viewer,
                                                                                             limit,
                                                                                             max_id),
                                           viewer)

    return (await seen_by(actor_url_from_username(claims.get("preferred_username") or claims.get("sub")))
            if conversation_id.isdigit() else
            [])

