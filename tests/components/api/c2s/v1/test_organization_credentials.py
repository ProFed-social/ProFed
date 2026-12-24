# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from profed.components.api.c2s.shared.auth import current_user
from profed.components.api.c2s.shared.organizations import storage as organizations_storage
from profed.components.api.c2s.v1.accounts import router as accounts_module
from profed.models.mastodon import Account

from _fakes import FakeOrganizations, organization_row


def amce_account() -> Account:
    return Account(id="2",
                   username="amce_",
                   acct="amce_",
                   display_name="AMCE Solutions",
                   uri="https://profed.example/actors/o1",
                   url="https://profed.example/@amce_",
                   source={"privacy": "public", "sensitive": False, "language": "en", "note": "", "fields": []})


@pytest.fixture
def organizations(monkeypatch):
    held = FakeOrganizations([organization_row()], [("o1", "bob", "member")])
    monkeypatch.setattr(organizations_storage, "storage", AsyncMock(return_value=held))
    return held


@pytest.fixture
def client(monkeypatch, fake_bus, organizations):
    async def credentials(username):
        return amce_account() if username == "o1" else None

    monkeypatch.setattr(accounts_module, "credential_account", credentials)
    app = FastAPI()
    app.include_router(accounts_module.router)
    app.dependency_overrides[current_user] = lambda: {"preferred_username": "o1",
                                                      "sub": "o1",
                                                      "person": "bob",
                                                      "organization": "o1"}
    return TestClient(app)


def published(fake_bus, topic):
    return fake_bus.topic(topic).published


def test_acting_for_an_organization_edits_its_profile(client, fake_bus):
    response = client.patch("/accounts/update_credentials",
                            data={"display_name": "AMCE Group",
                                  "note": "We **build**",
                                  "fields_attributes[0][name]": "Web",
                                  "fields_attributes[0][value]": "https://amce.example"})

    [edited] = published(fake_bus, "organizations")

    assert (edited["event_type"], edited["object_id"], edited["payload"]["by"]) == ("profile_edited", "o1", "bob")
    assert edited["payload"]["profile"] == {"name": "AMCE Group",
                                            "summary": "<p>We <strong>build</strong></p>",
                                            "fields": [{"name": "Web", "value": "https://amce.example"}]}
    assert published(fake_bus, "users") == []
    assert response.json()["display_name"] == "AMCE Group"
    assert response.json()["note"] == "<p>We <strong>build</strong></p>"
    assert response.json()["source"]["note"] == "We **build**"


def test_an_organization_without_a_name_shows_its_handle(client, fake_bus):
    response = client.patch("/accounts/update_credentials", data={"display_name": " "})

    assert response.json()["display_name"] == "amce_"
    assert published(fake_bus, "organizations")[0]["payload"]["profile"] == {"name": None}


def test_switches_of_a_person_leave_an_organization_alone(client, fake_bus):
    response = client.patch("/accounts/update_credentials", data={"locked": "true", "bot": "true", "slogan": "Hi"})

    assert response.status_code == 200
    assert published(fake_bus, "organizations") == []
    assert published(fake_bus, "users") == []
    assert response.json()["locked"] is False


def test_an_unchanged_name_writes_nothing(client, fake_bus):
    client.patch("/accounts/update_credentials", data={"display_name": "AMCE Solutions"})

    assert published(fake_bus, "organizations") == []


def test_the_preferences_belong_to_the_organization_and_record_the_person(client, fake_bus):
    client.patch("/accounts/update_credentials", data={"source[privacy]": "unlisted"})

    assert published(fake_bus, "preferences") == [{"event_type": "updated",
                                                   "object_id": "o1",
                                                   "payload": {"privacy": "unlisted", "person": "bob"}}]


def test_a_profile_edit_alone_writes_no_preferences(client, fake_bus):
    client.patch("/accounts/update_credentials", data={"display_name": "AMCE Group"})

    assert published(fake_bus, "preferences") == []


def test_an_organization_gone_meanwhile_ends_the_token(client, fake_bus, organizations):
    organizations.rows.clear()

    response = client.patch("/accounts/update_credentials", data={"display_name": "AMCE Group"})

    assert response.status_code == 401
    assert published(fake_bus, "organizations") == []

