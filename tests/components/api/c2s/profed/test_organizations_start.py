# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from unittest.mock import AsyncMock, Mock

import pytest

from profed.components.api.c2s.profed.organizations import start
from profed.components.api.c2s.shared.actors import storage as actors_storage
from profed.components.api.c2s.shared.organizations import storage as organizations_storage
from profed.components.api.c2s.v1.accounts.credentials.profile import creation
from profed.handles import is_marked_as_organization
from profed.topics.organizations_topic import naming, validate_organizations_event
from profed.topics.users_topic import validate_users_event

from _fakes import FakeOrganizations, configured, organization_row


@pytest.fixture(autouse=True)
def instance():
    with configured({"profed": {"run": "", "admin_username": "root"}, "web_server": {"domain": "profed.example"}}):
        yield


def known(monkeypatch, *users, organizations=()):
    async def fetch(username):
        return {"username": username} if username in users else None

    monkeypatch.setattr(actors_storage, "storage", AsyncMock(return_value=Mock(fetch=fetch)))
    monkeypatch.setattr(organizations_storage, "storage", AsyncMock(return_value=FakeOrganizations(organizations)))


def moderators(owner):
    return organization_row("m1", "mod_", owner, name="profed.example Moderation")


async def test_a_missing_admin_is_created(monkeypatch, fake_bus):
    known(monkeypatch, organizations=[moderators("root")])

    await start.established()

    [event] = fake_bus.topic("users").published
    assert (event["event_type"], event["object_id"]) == ("created", "root")
    assert {key: event["payload"][key] for key in ("name", "summary", "fields")} == {
        "name": "profed.example ProFed Administrator",
        "summary": "<p>Administrator account at profed.example</p>",
        "fields": [{"name": "Server", "value": "https://profed.example/"}]}
    assert event["payload"]["private_key_pem"].startswith("-----BEGIN")
    assert creation("root") in fake_bus.topic("users")._published_ids
    assert validate_users_event("created", event["payload"]) == event["payload"]


async def test_an_existing_admin_stays_as_it_is(monkeypatch, fake_bus):
    known(monkeypatch, "root", organizations=[moderators("root")])

    await start.established()

    assert fake_bus.topic("users").published == []
    assert fake_bus.topic("organizations").published == []


async def test_missing_moderators_are_founded_for_the_admin(monkeypatch, fake_bus):
    known(monkeypatch, "root")

    await start.established()

    [event] = fake_bus.topic("organizations").published
    assert event["event_type"] == "founded"
    assert {key: event["payload"][key] for key in ("by", "segment", "owner", "name")} == {
        "by": "root",
        "segment": "mod",
        "owner": {"user": "root"},
        "name": "profed.example Moderation"}
    assert is_marked_as_organization(event["object_id"]) and event["object_id"] != "mod_"
    assert naming("mod") in fake_bus.topic("organizations")._published_ids
    assert validate_organizations_event("founded", event["payload"]) == event["payload"]


async def test_a_new_admin_takes_the_moderators_over(monkeypatch, fake_bus):
    known(monkeypatch, "root", "admin", organizations=[moderators("admin")])

    await start.established()

    assert fake_bus.topic("organizations").published == [{"event_type": "admin_configured",
                                                         "object_id": "m1",
                                                          "payload": {"admin": "root"}}]


async def test_starting_twice_founds_and_creates_once(monkeypatch, fake_bus):
    known(monkeypatch)

    await start.established()
    await start.established()

    assert [event["event_type"] for event in fake_bus.topic("users").published] == ["created"]
    assert [event["event_type"] for event in fake_bus.topic("organizations").published] == ["founded"]

