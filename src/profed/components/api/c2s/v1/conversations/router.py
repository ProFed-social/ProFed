# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio
from fastapi import APIRouter, Depends, Query
from typing import Annotated, Optional
from profed.identity import actor_url_from_username
from profed.models.mastodon import Account, Conversation, placeholder_account
from profed.components.api.c2s.shared.auth import current_user
from profed.components.api.c2s.shared.pagination import cursor_in, only, paginated
from profed.components.api.c2s.shared.conversations import storage as conversations
from profed.components.api.c2s.shared.known_accounts import storage as known_accounts
from profed.components.api.c2s.shared.statuses import as_objects
from profed.components.api.c2s.shared.statuses import service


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
    rows = await (await conversations.storage()).conversations_of(viewer, limit, max_id)
    if not rows:
        return []

    objects = await as_objects.storage()
    accounts = await known_accounts.storage()
    last_status = {status.url: status
                   for status in await service.make_statuses(
                       await objects.rows_for_urls([row["last_message"] for row in rows], viewer), viewer)}
    roots = await objects.mastodon_ids_for([row["conversation_id"] for row in rows])

    async def accounts_of(actor_urls):
        async def resolve(actor_url):
            entry = await accounts.get_by_actor_url(actor_url)
            return Account.model_validate(entry["account"]) if entry else placeholder_account(actor_url)
        return await asyncio.gather(*(resolve(actor_url) for actor_url in actor_urls))

    return [{"cursor": row["cursor"],
             "conversation": Conversation(id=roots.get(row["conversation_id"], row["conversation_id"]),
                                          accounts=await accounts_of(row["accounts"]),
                                          last_status=last_status.get(row["last_message"]))}
            for row in rows]


@router.get("/conversations/{conversation_id}/messages")
@paginated()
async def conversation_messages(conversation_id: str,
                                claims: Annotated[dict, Depends(current_user)],
                                limit: int = Query(default=40, ge=1, le=80),
                                max_id: Optional[str] = Query(default=None)):
    async def seen_by(viewer: str) -> list:
        return await service.make_statuses(await (await conversations.storage()).messages_of(await root_url(),
                                                                                             viewer,
                                                                                             limit,
                                                                                             max_id),
                                           viewer)

    async def root_url() -> str:
        return await (await as_objects.storage()).url_for(conversation_id) or conversation_id

    return await seen_by(actor_url_from_username(claims.get("preferred_username") or claims.get("sub")))

