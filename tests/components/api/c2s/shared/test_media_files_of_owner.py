# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import HTTPException

from profed.components.api.c2s.shared.media import files
from profed.components.api.config import cfg
from profed.models.mastodon import Account


def account(**pictures) -> Account:
    return Account(id="1", username="alice", acct="alice", display_name="Alice", url="https://example.com/", **pictures)


async def owner_with(found, claims: dict):
    with patch.object(files, "resolve_actor", AsyncMock(return_value=found)), \
         patch.dict(cfg, {"media_unused_after_hours": 24.0}):
        return await files.owner_of(claims)


def acting() -> dict:
    return {"preferred_username": "o1", "sub": "o1", "person": "alice", "organization": "o1"}


@pytest.mark.asyncio
async def test_the_owner_is_whoever_acts():
    owner = await owner_with(account(), acting())

    assert owner.uploader == files.acct_from_username("o1")
    assert owner.actor_url.endswith("/actors/o1")


@pytest.mark.asyncio
async def test_the_pictures_of_the_profile_are_known():
    owner = await owner_with(account(avatar="https://example.com/a_large", header="https://example.com/b_wide"),
                             {"preferred_username": "alice"})

    assert owner.pictures == ["https://example.com/a_large", "https://example.com/b_wide"]


@pytest.mark.asyncio
async def test_a_profile_without_pictures_has_none():
    assert (await owner_with(account(avatar="", header=""), {"preferred_username": "alice"})).pictures == []


@pytest.mark.asyncio
async def test_a_file_has_a_day_to_find_its_post():
    owner = await owner_with(account(), {"preferred_username": "alice"})

    assert abs(datetime.now(timezone.utc) - timedelta(hours=24) - owner.unused_before) < timedelta(minutes=1)


@pytest.mark.asyncio
async def test_without_an_account_nothing_can_be_said_about_its_pictures():
    with pytest.raises(HTTPException) as refused:
        await owner_with(None, {"preferred_username": "alice"})

    assert (refused.value.status_code, refused.value.detail) == (404, "account_not_found")


@pytest.mark.asyncio
@pytest.mark.parametrize("claims, payload", [({"preferred_username": "alice"}, {}), (acting(), {"person": "alice"})])
async def test_every_file_gets_its_own_event(fake_bus, claims, payload):
    await files.publish_deleted(["a", "b"], claims)

    assert fake_bus.topic("media").published == [{"event_type": "deleted", "object_id": file_id, "payload": payload}
                                                 for file_id in ("a", "b")]


@pytest.mark.asyncio
async def test_without_files_the_bus_is_left_alone(fake_bus):
    with patch.object(fake_bus.topic("media"), "publish") as publish:
        await files.publish_deleted([], {"preferred_username": "alice"})

    publish.assert_not_called()

