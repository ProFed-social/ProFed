# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from profed.components.api.s2s.webfinger import storage as storage_module
from profed.components.api.s2s.webfinger.router import router
from profed.components.api.s2s.webfinger.service import resolve_acct_from_actor_url

from _fakes import FakeWebfingerStorage, configured


@pytest.fixture(autouse=True)
def instance():
    with configured({"web_server": {"domain": "example.com"}, "profed": {"run": "api"}}):
        yield


@pytest.fixture(autouse=True)
def names(monkeypatch):
    fake = FakeWebfingerStorage({"alice": "alice", "4f2a_": "amce_"}, {"acme_": "4f2a_"})
    monkeypatch.setattr(storage_module, "storage", AsyncMock(return_value=fake))
    return fake


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(router)
    return TestClient(app, raise_server_exceptions=False)


def asked(client, resource):
    return client.get("/.well-known/webfinger", params={"resource": resource})


def found(acct, actor_url):
    return {"subject": f"acct:{acct}",
            "links": [{"rel": "self", "type": "application/activity+json", "href": actor_url}]}


def test_a_person_is_found_by_its_name(client):
    assert asked(client, "acct:alice@example.com").json() == found("alice@example.com",
                                                                   "https://example.com/actors/alice")


def test_an_organization_is_found_by_its_handle_at_its_own_address(client):
    assert asked(client, "acct:amce_@example.com").json() == found("amce_@example.com",
                                                                   "https://example.com/actors/4f2a_")


def test_a_former_handle_leads_to_the_current_one(client):
    assert asked(client, "acct:acme_@example.com").json() == found("amce_@example.com",
                                                                   "https://example.com/actors/4f2a_")


def test_the_address_of_an_organization_names_its_handle(client):
    assert asked(client, "https://example.com/actors/4f2a_").json() == found("amce_@example.com",
                                                                             "https://example.com/actors/4f2a_")


@pytest.mark.parametrize("url", ["https://example.com/actors/alice", "https://example.com/actors/alice/"])
def test_the_address_of_a_person_names_the_person(client, url):
    assert asked(client, url).json() == found("alice@example.com", "https://example.com/actors/alice")


@pytest.mark.parametrize("resource", ["acct:unknown@example.com",
                                      "acct:4f2a_@example.com",
                                      "https://example.com/actors/unknown",
                                      "https://example.com/actors/amce_",
                                      "https://example.com/actors/alice/inbox",
                                      "https://example.com/users/alice",
                                      "https://other.example.com/actors/alice"])
def test_nobody_else_is_found(client, resource):
    assert asked(client, resource).status_code == 404


@pytest.mark.parametrize("resource", ["acct:example.com@example.com", "https://example.com/actor"])
def test_the_instance_is_found(client, resource):
    assert asked(client, resource).json() == found("example.com@example.com", "https://example.com/actor")


def test_a_broken_storage_is_an_error(client, names):
    names.username_of = AsyncMock(side_effect=RuntimeError("DB error"))

    assert asked(client, "acct:alice@example.com").status_code == 500


async def test_a_foreign_address_has_no_acct():
    assert await resolve_acct_from_actor_url("https://other.example.com/actors/alice") is None


def test_webfinger_invalid_resource(client):
    response = client.get("/.well-known/webfinger?resource=invalid")

    assert response.status_code == 422


def test_webfinger_missing_resource(client):
    response = client.get("/.well-known/webfinger")

    assert response.status_code == 422

