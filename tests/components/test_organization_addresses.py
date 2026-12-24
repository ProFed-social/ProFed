# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime, timezone
from unittest.mock import AsyncMock, Mock

import pytest

from profed import identity
from profed.components.local_accounts import translator as local_accounts
from profed.components.organization_account import storage as account_storage
from profed.components.organization_account import translator as organization_account
from profed.components.organization_actor import storage as actor_storage
from profed.components.organization_actor import translator as organization_actor

from _fakes import configured


@pytest.fixture(autouse=True)
def instance():
    with configured({"profed": {"run": ""}, "web_server": {"domain": "profed.example"}}):
        yield


@pytest.fixture(autouse=True)
def stores(monkeypatch):
    actors = Mock(ensure_schema=AsyncMock(),
                  founded=AsyncMock(),
                  relatives=AsyncMock(return_value={"parent": None, "children": []}))
    counts = Mock(count_follows=AsyncMock(return_value=(0, 0)), count_statuses=AsyncMock(return_value=0))
    monkeypatch.setattr(actor_storage, "storage", AsyncMock(return_value=actors))
    monkeypatch.setattr(account_storage, "storage", AsyncMock(return_value=counts))
    return actors


def at() -> datetime:
    return datetime(2026, 12, 23, tzinfo=timezone.utc)


def founded(handle: str) -> dict:
    return {"by": "alice",
            "segment": handle[:-1].split(".")[0],
            "owner": {"user": "alice"},
            "public_key_pem": "PUBLIC KEY",
            "private_key_pem": "PRIVATE KEY"}


def handed_on(fake_bus, topic: str) -> None:
    fake_bus.topic(topic).messages = [(number, event["event_type"], event["object_id"], at(), event["payload"])
                                      for number, event in enumerate(fake_bus.topic(topic).published, start=1)]


def stored(handle: str) -> dict:
    return {"id": "4f2a_",
            "handle": handle,
            "profile": {},
            "public_key_pem": "PUBLIC KEY",
            "published": at().isoformat(),
            "owner_organization": None}


async def known_account(fake_bus, stores, handle: str) -> tuple[str, dict]:
    stores.founded.return_value = stored(handle)
    fake_bus.topic("organizations").messages = [(1, "founded", "4f2a_", at(), founded(handle))]
    await organization_actor.rebuild()
    handed_on(fake_bus, "organization_actors")
    await organization_account.handle_organization_events()
    handed_on(fake_bus, "accounts")
    await local_accounts.rebuild()
    [event] = fake_bus.topic("known_accounts").published
    return event["object_id"], event["payload"]


@pytest.mark.parametrize("handle", ["amce_", "acme_", "press.amce_"])
async def test_an_organization_is_known_under_its_address_whatever_its_handle(fake_bus, stores, handle):
    account_id, account = await known_account(fake_bus, stores, handle)

    assert account_id == account["id"] == identity.account_id("4f2a_@profed.example")
    assert (account["uri"], account["url"], account["acct"]) == ("https://profed.example/actors/4f2a_",
                                                                 f"https://profed.example/@{handle}",
                                                                 f"{handle}@profed.example")

