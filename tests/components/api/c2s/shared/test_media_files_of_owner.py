# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime, timedelta, timezone
from typing import Optional
from unittest.mock import AsyncMock, Mock, call, patch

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


def kept(*descriptions) -> Mock:
    return Mock(owned_by=AsyncMock(side_effect=[[{"description": text}] for text in descriptions]))


def chart(description: Optional[str] = "A chart") -> dict:
    return {"file_id": "abc", "uploader": "alice@example.com", "description": description, "size": 5}


async def described(store: Mock, file: dict, text: str, claims: dict, patience: float = 1.0) -> dict:
    with patch.object(files, "storage", AsyncMock(return_value=store)), \
         patch.dict(cfg, {"media_visible_timeout": patience}):
        return await files.described(file, text, claims)


@pytest.mark.asyncio
@pytest.mark.parametrize("claims, person", [({"preferred_username": "alice"}, {}), (acting(), {"person": "alice"})])
async def test_a_new_description_is_an_event_that_has_arrived(fake_bus, claims, person):
    store = kept("A chart", "A chart", "A bar chart")

    assert await described(store, chart(), "A bar <b>chart</b>", claims) == {**chart(), "description": "A bar chart"}
    assert fake_bus.topic("media").published == [{"event_type": "described",
                                                  "object_id": "abc",
                                                  "payload": {"description": "A bar chart", **person}}]
    assert store.owned_by.await_args_list == [call(["abc"], "alice@example.com")] * 3


@pytest.mark.asyncio
async def test_an_empty_description_takes_the_old_one_away(fake_bus):
    assert (await described(kept(None), chart(), "", {"preferred_username": "alice"}))["description"] is None
    assert [event["payload"] for event in fake_bus.topic("media").published] == [{"description": None}]


@pytest.mark.asyncio
@pytest.mark.parametrize("before, text", [("A chart", "A chart"), (None, "")])
async def test_the_same_description_again_is_no_event(fake_bus, before, text):
    assert await described(kept(), chart(before), text, {"preferred_username": "alice"}) == chart(before)
    assert fake_bus.topic("media").published == []


@pytest.mark.asyncio
async def test_a_description_that_never_arrives_is_reported(fake_bus):
    with pytest.raises(HTTPException) as refused:
        await described(Mock(owned_by=AsyncMock(return_value=[{"description": "A chart"}])),
                        chart(),
                        "A bar chart",
                        {"preferred_username": "alice"},
                        0.03)

    assert (refused.value.status_code, refused.value.detail) == (503, "attachment_not_ready")


@pytest.mark.asyncio
async def test_nobody_waits_for_a_file_that_was_deleted_meanwhile(fake_bus):
    gone = Mock(owned_by=AsyncMock(return_value=[]))

    assert (await described(gone, chart(), "A bar chart", {"preferred_username": "alice"}))["file_id"] == "abc"


@pytest.mark.asyncio
async def test_a_file_is_looked_up_among_those_of_whoever_acts():
    store = Mock(file=AsyncMock(return_value=chart()))

    with patch.object(files, "storage", AsyncMock(return_value=store)), \
         patch.object(files, "owner_of", AsyncMock(return_value="o1")) as owner:
        assert await files.owned_file("abc", acting()) == chart()

    owner.assert_awaited_once_with(acting())
    store.file.assert_awaited_once_with("o1", "abc")

