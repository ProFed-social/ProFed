# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime, timedelta, timezone
from typing import Optional

from profed.components.api.c2s.shared.actors.service import resolve_actor
from profed.components.api.c2s.shared.auth import acting_url, claimed_username, recorded_person
from profed.components.api.c2s.shared.media.storage import Owner, storage
from profed.components.api.c2s.shared.media.visible import until_visible
from profed.components.api.config import cfg
from profed.components.api.http import not_found_if_none
from profed.core.message_bus import message_bus
from profed.identity import acct_from_username
from profed.models.mastodon import Account
from profed.sanitize import strip_tags


async def owner_of(claims: dict) -> Owner:
    def owner(account: Account) -> Owner:
        return Owner(acct_from_username(claimed_username(claims)),
                     acting_url(claims),
                     [picture for picture in (account.avatar, account.header) if picture],
                     datetime.now(timezone.utc) - timedelta(hours=cfg["media_unused_after_hours"]))

    return owner(not_found_if_none(await resolve_actor(claimed_username(claims)), "account_not_found"))


async def owned_file(file_id: str, claims: dict) -> Optional[dict]:
    return await (await storage()).file(await owner_of(claims), file_id)


async def described(file: dict, description: str, claims: dict) -> dict:
    text = strip_tags(description) or None

    async def readable() -> bool:
        return all(stored["description"] != file["description"]
                   for stored in await (await storage()).owned_by([file["file_id"]], file["uploader"]))

    async def announced() -> None:
        async with message_bus().topic("media").publish() as publish:
            await publish(event_type="described",
                          object_id=file["file_id"],
                          payload={"description": text, **recorded_person(claims)})

        await until_visible(readable)

    if text != file["description"]:
        await announced()

    return {**file, "description": text}


async def publish_deleted(file_ids: list[str], claims: dict) -> None:
    if file_ids:
        async with message_bus().topic("media").publish() as publish:
            for file_id in file_ids:
                await publish(event_type="deleted", object_id=file_id, payload=recorded_person(claims))

