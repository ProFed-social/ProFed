# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock

import pytest

from profed.components.api.c2s.shared.known_accounts import storage as storage_module
from profed.components.api.c2s.shared.known_accounts.service import with_successor
from profed.models.mastodon import Account

from _fakes import configured


def address(host):
    return f"https://{host}/users/acme"


def account(host):
    return Account.from_actor({"type": "Organization", "name": f"ACME at {host}"},
                              acct=f"acme@{host}",
                              uri=address(host),
                              url=f"https://{host}/@acme")


def row(host, moved_to=None, also_known_as=(), seen=timedelta()):
    return {"account_id": 1,
            "acct": f"acme@{host}",
            "actor_url": address(host),
            "account": {**account(host).model_dump(), "moved_to": moved_to, "also_known_as": list(also_known_as)},
            "last_webfinger_at": datetime.now(timezone.utc) - seen}


@pytest.fixture(autouse=True)
def instance():
    with configured({"profed": {"run": ""}, "web_server": {"domain": "profed.example"}}):
        yield


@pytest.fixture
def known(monkeypatch):
    def holding(*rows):
        by_url = {found["actor_url"]: found for found in rows}
        monkeypatch.setattr(storage_module, "_instance", AsyncMock(get_by_actor_url=AsyncMock(side_effect=by_url.get)))

    return holding


def requested(fake_bus):
    return [(event["event_type"], event["object_id"]) for event in fake_bus.topic("unknown_actors").published]


def successor(found):
    assert found.moved is not None
    return found.moved


async def test_an_account_that_moved_shows_the_new_one(fake_bus, known):
    known(row("old.example", moved_to=address("new.example")),
          row("new.example", also_known_as=[address("older.example"), address("old.example")]))

    found = successor(await with_successor(account("old.example")))

    assert (found.acct, found.display_name, found.moved) == ("acme@new.example", "ACME at new.example", None)
    assert requested(fake_bus) == []


async def test_nobody_can_claim_to_have_become_someone_else(fake_bus, known):
    known(row("old.example", moved_to=address("new.example")), row("new.example"))

    assert (await with_successor(account("old.example"))).moved is None


async def test_nobody_can_claim_to_be_the_successor_of_someone_else(fake_bus, known):
    known(row("old.example"), row("new.example", also_known_as=[address("old.example")]))

    assert (await with_successor(account("old.example"))).moved is None


async def test_an_unknown_new_account_is_asked_for(fake_bus, known):
    known(row("old.example", moved_to=address("new.example")))

    assert (await with_successor(account("old.example"))).moved is None
    assert requested(fake_bus) == [("discovered_url", address("new.example"))]


async def test_an_account_nobody_has_stored_stays_as_it_is(fake_bus, known):
    known()
    stranger = account("old.example")

    assert await with_successor(stranger) is stranger

