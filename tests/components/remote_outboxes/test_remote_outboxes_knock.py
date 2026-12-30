# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime, timedelta, timezone

import pytest

from profed.components.remote_outboxes.knock import knock


def noon() -> datetime:
    return datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)


def mia() -> str:
    return "https://masto.example/users/mia"


def alice() -> str:
    return "https://example.com/actors/alice"


@pytest.fixture
def profiles(store):
    store.profiles = {"alice": {"id": alice(), "type": "Person", "preferredUsername": "alice"}}


def queued(fake_bus) -> list:
    return fake_bus.topic("deliveries").published


async def test_a_server_gets_the_profile_of_somebody_who_follows_there(fake_bus, store, profiles):
    await knock(mia(), ["bob", "alice"], noon())

    [message] = queued(fake_bus)
    activity = message["payload"]["activity"]
    assert (message["event_type"], message["payload"]["username"]) == ("queued", "alice")
    assert message["object_id"] == f"{activity['id']}|{mia()}"
    assert (activity["type"], activity["actor"], activity["object"]["id"]) == ("Update", alice(), alice())
    assert activity["to"] == ["https://www.w3.org/ns/activitystreams#Public"]


@pytest.mark.parametrize("actor_url, later, times", [("https://masto.example/users/sam", timedelta(hours=1), 1),
                                                     ("https://other.example/users/sam", timedelta(hours=1), 2),
                                                     (mia(), timedelta(days=1), 2)])
async def test_a_server_is_told_once_a_day(fake_bus, store, profiles, actor_url, later, times):
    await knock(mia(), ["alice"], noon())
    await knock(actor_url, ["alice"], noon() + later)

    assert len(queued(fake_bus)) == times


async def test_every_knock_is_an_activity_of_its_own(fake_bus, store, profiles):
    await knock(mia(), ["alice"], noon())
    await knock(mia(), ["alice"], noon() + timedelta(days=1))

    assert len({message["payload"]["activity"]["id"] for message in queued(fake_bus)}) == 2


async def test_without_a_profile_nobody_knocks(fake_bus, store):
    await knock(mia(), ["alice"], noon())

    assert queued(fake_bus) == []

