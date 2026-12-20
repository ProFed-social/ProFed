# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import re
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from profed.components.api.c2s.oauth import projection as oauth_projection
from profed.components.api.c2s.oauth import router as oauth_router_module
from profed.components.api.c2s.shared.actors import storage as actors_storage
from profed.components.api.c2s.shared.organizations import storage as organizations_storage
from profed.models.mastodon import placeholder_avatar

from _fakes import FakeOrganizations, organization_row

CONFIG = {"oidc_issuer":      "https://cloud.example.com/",
          "oidc_client_id":  "profed",
          "oidc_client_secret": "secret",
          "oidc_callback_url": "https://profed.example.com/oauth/callback"}

APP = {"client_id":     "abc123",
       "client_secret": "appsecret",
       "client_name":   "TestApp",
       "redirect_uris": "https://app.example.com/callback",
       "scopes":        "read write"}


def memory_store():
    entries: dict = {}

    async def get(key):
        return entries.get(key, (None, None))[0]

    async def kept(key, value, ttl=None):
        entries[key] = (value, ttl)

    async def delete(key):
        entries.pop(key, None)

    return SimpleNamespace(entries=entries, get=get, set=kept, delete=delete)


@pytest.fixture
def store():
    shared = memory_store()
    with patch("profed.components.api.c2s.oauth.router.key_value_store", return_value=shared):
        yield shared


def instance():
    oauth_router_module.init(CONFIG)
    app = FastAPI()
    app.include_router(oauth_router_module.router)
    return TestClient(app, follow_redirects=False)


@pytest.fixture
def organizations(monkeypatch):
    held = FakeOrganizations()
    monkeypatch.setattr(organizations_storage, "storage", AsyncMock(return_value=held))
    return held


@pytest.fixture
def accounts(monkeypatch):
    known: dict = {}

    async def fetch(username):
        return known.get(username)

    monkeypatch.setattr(actors_storage, "storage", AsyncMock(return_value=SimpleNamespace(fetch=fetch)))
    return known


@pytest.fixture
def client(fake_bus, store, organizations, accounts):
    return instance()


def authorized(client, identity=None):
    redirect = AsyncMock(return_value="https://cloud.example.com/authorize")
    with patch("profed.components.api.c2s.oauth.router.get_app", return_value=APP), \
         patch("profed.components.api.c2s.oauth.router.authorization_url", new=redirect):
        client.get("/oauth/authorize"
                   "?response_type=code"
                   "&client_id=abc123"
                   "&redirect_uri=https://app.example.com/callback"
                   "&state=app-state" +
                   (f"&profed_identity={identity}" if identity else ""))
    return redirect.await_args_list[0].kwargs["state"]


def called_back(client, state, claims=None, issued=None):
    with patch("profed.components.api.c2s.oauth.router.exchange_code",
               new=AsyncMock(return_value={"id_token": "the_jwt"})), \
         patch("profed.components.api.c2s.oauth.router.claims_of",
               new=claims or AsyncMock(return_value={"preferred_username": "alice"})), \
         patch("profed.components.api.c2s.oauth.router.issue_code",
               new=issued or AsyncMock(return_value="profed-code")):
        return client.get(f"/oauth/callback?code=nc_code&state={state}")


def test_authorize_unknown_client_returns_401(client):
    with patch("profed.components.api.c2s.oauth.router.get_app", return_value=None):
        response = client.get("/oauth/authorize"
                              "?response_type=code"
                              "&client_id=unknown"
                              "&redirect_uri=https://app.example.com/callback")
    assert response.status_code == 401


def test_authorize_invalid_redirect_uri_returns_400(client):
    with patch("profed.components.api.c2s.oauth.router.get_app", return_value=APP):
        response = client.get("/oauth/authorize"
                              "?response_type=code"
                              "&client_id=abc123"
                              "&redirect_uri=https://evil.example.com/callback")
    assert response.status_code == 400


def test_authorize_redirects_to_nextcloud(client):
    with patch("profed.components.api.c2s.oauth.router.get_app", return_value=APP), \
         patch("profed.components.api.c2s.oauth.router.authorization_url",
               new=AsyncMock(return_value="https://cloud.example.com/authorize")):
        response = client.get("/oauth/authorize"
                              "?response_type=code"
                              "&client_id=abc123"
                              "&redirect_uri=https://app.example.com/callback")
    assert response.status_code == 307
    assert response.headers["location"] == "https://cloud.example.com/authorize"


def test_authorize_reports_an_unreachable_identity_provider(client):
    with patch("profed.components.api.c2s.oauth.router.get_app", return_value=APP), \
         patch("profed.components.api.c2s.oauth.router.authorization_url",
               new=AsyncMock(side_effect=TimeoutError("too slow"))):
        response = client.get("/oauth/authorize"
                              "?response_type=code"
                              "&client_id=abc123"
                              "&redirect_uri=https://app.example.com/callback")

    assert response.status_code == 503
    assert response.json()["detail"] == "identity_provider_unavailable"


def test_a_failed_authorize_leaves_no_pending_state(client, store):
    with patch("profed.components.api.c2s.oauth.router.get_app", return_value=APP), \
         patch("profed.components.api.c2s.oauth.router.authorization_url",
               new=AsyncMock(side_effect=TimeoutError("too slow"))):
        client.get("/oauth/authorize"
                   "?response_type=code"
                   "&client_id=abc123"
                   "&redirect_uri=https://app.example.com/callback")

    assert store.entries == {}


def test_authorize_keeps_the_pending_state_in_the_key_value_store(client, store):
    state = authorized(client)

    assert store.entries == {f"api:oauth:state:{state}": ({"client_id": "abc123",
                                                           "redirect_uri": "https://app.example.com/callback",
                                                           "state": "app-state",
                                                           "identity": ""},
                                                          oauth_router_module.state_ttl())}


def test_authorize_keeps_the_wish_to_sign_in_as_a_person(client, store):
    state = authorized(client, "person")

    assert store.entries[f"api:oauth:state:{state}"][0]["identity"] == "person"


def test_a_callback_on_another_instance_finds_the_pending_state(client, store):
    state = authorized(client)
    response = called_back(instance(), state)
    target = urlparse(response.headers["location"])

    assert response.status_code == 307
    assert f"{target.scheme}://{target.netloc}{target.path}" == "https://app.example.com/callback"
    assert parse_qs(target.query) == {"code": ["profed-code"], "state": ["app-state"]}


def test_a_pending_state_is_used_once(client, store):
    state = authorized(client)
    called_back(client, state)

    assert store.entries == {}
    assert called_back(client, state).status_code == 400


def test_the_callback_checks_the_token_for_this_application(client, store):
    claims = AsyncMock(return_value={"preferred_username": "alice"})
    called_back(client, authorized(client), claims)

    claims.assert_awaited_once_with("https://cloud.example.com/", "profed", "the_jwt")


def test_a_refused_token_ends_the_login(client, store):
    response = called_back(client, authorized(client), AsyncMock(return_value=None))

    assert response.status_code == 502
    assert response.json()["detail"] == "invalid_token"


@pytest.mark.parametrize("claims", [{"preferred_username": "amce_"}, {"sub": "amce_"}])
def test_a_name_marked_as_organization_does_not_sign_in(client, store, claims):
    issued = AsyncMock(return_value="profed-code")

    response = called_back(client, authorized(client), AsyncMock(return_value=claims), issued)

    assert (response.status_code, response.json()["detail"]) == (403, "reserved_username")
    issued.assert_not_awaited()


def test_claims_without_a_name_end_the_login(client, store):
    response = called_back(client, authorized(client), AsyncMock(return_value={"email": "alice@example.com"}))

    assert (response.status_code, response.json()["detail"]) == (502, "invalid_token")


def test_an_underscore_inside_the_name_is_fine(client, store):
    response = called_back(client, authorized(client), AsyncMock(return_value={"preferred_username": "a_b"}))

    assert response.status_code == 307


def test_callback_invalid_state_returns_400(client):
    response = client.get("/oauth/callback?code=nc_code&state=unknown_state")
    assert response.status_code == 400


def test_token_invalid_client_returns_401(client):
    with patch("profed.components.api.c2s.oauth.router.get_app", return_value=None):
        response = client.post("/oauth/token",
                               data={"grant_type":    "authorization_code",
                                     "code":          "somecode",
                                     "client_id":     "unknown",
                                     "client_secret": "wrong"})
    assert response.status_code == 401


def test_token_invalid_code_returns_400(client):
    with patch("profed.components.api.c2s.oauth.router.get_app", return_value=APP), \
         patch("profed.components.api.c2s.oauth.router.get_code", return_value=None):
        response = client.post("/oauth/token",
                               data={"grant_type":    "authorization_code",
                                     "code":          "badcode",
                                     "client_id":     "abc123",
                                     "client_secret": "appsecret"})
    assert response.status_code == 400


def test_token_success_returns_access_token(client, fake_bus):
    code_entry = {"code":       "mycode",
                  "client_id":  "abc123",
                  "username":   "alice",
                  "id_token":   "the_jwt",
                  "expires_at": time.time() + 600}
    with patch("profed.components.api.c2s.oauth.router.get_app", return_value=APP), \
         patch("profed.components.api.c2s.oauth.router.get_code", return_value=code_entry), \
         patch("profed.components.api.c2s.oauth.router.consume_code", new=AsyncMock()):
        response = client.post("/oauth/token",
                               data={"grant_type":    "authorization_code",
                                     "code":          "mycode",
                                     "client_id":     "abc123",
                                     "client_secret": "appsecret"})
    assert response.status_code == 200
    data = response.json()
    assert isinstance(data["access_token"], str)
    assert re.fullmatch("[a-zA-Z0-9_-]*", data["access_token"])
    assert data["token_type"] == "Bearer"


def member_of_amce(organizations, role="member", owner="carol"):
    organizations.rows["o1"] = organization_row(owner_user=owner)
    organizations.role_rows.add(("o1", "alice", role))


def choice_in(response) -> str:
    target = urlparse(response.headers["location"])
    assert target.path == "/sign-in-as"
    return parse_qs(target.query)["choice"][0]


def an_account(username, **details):
    return {"id": "1", "username": username, "acct": username, "display_name": "", "url": "", **details}


def test_someone_who_may_act_for_an_organization_chooses(client, store, organizations):
    member_of_amce(organizations)
    issued = AsyncMock(return_value="profed-code")

    response = called_back(client, authorized(client), issued=issued)
    choice = choice_in(response)

    assert response.status_code == 307
    assert store.entries[f"api:oauth:choice:{choice}"] == ({"client_id": "abc123",
                                                            "redirect_uri": "https://app.example.com/callback",
                                                            "state": "app-state",
                                                            "identity": "",
                                                            "username": "alice",
                                                            "id_token": "the_jwt"},
                                                           oauth_router_module.state_ttl())
    issued.assert_not_awaited()


def test_an_owner_chooses_too(client, store, organizations):
    organizations.rows["o1"] = organization_row()

    assert choice_in(called_back(client, authorized(client)))


def test_a_manager_alone_signs_in_as_a_person(client, store, organizations):
    member_of_amce(organizations, "manager")

    response = called_back(client, authorized(client))

    assert urlparse(response.headers["location"]).netloc == "app.example.com"


def test_a_client_that_wants_the_person_gets_no_choice(client, store, organizations):
    member_of_amce(organizations)

    response = called_back(client, authorized(client, "person"))

    assert urlparse(response.headers["location"]).netloc == "app.example.com"
    assert not [key for key in store.entries if key.startswith("api:oauth:choice:")]


def chosen_in(client):
    return choice_in(called_back(client, authorized(client)))


def test_the_choice_shows_name_handle_and_avatar(client, store, organizations, accounts):
    member_of_amce(organizations)
    accounts["alice"] = an_account("alice", display_name="Alice", avatar="https://profed.example.com/media/a.png")
    accounts["amce_"] = an_account("amce_", display_name="AMCE")

    with patch("profed.components.api.c2s.oauth.router.get_app", return_value=APP):
        response = client.get(f"/oauth/choices/{chosen_in(client)}")

    assert response.json() == {"application": "TestApp",
                               "identities": [{"identity": "person",
                                               "name": "Alice",
                                               "handle": "alice",
                                               "avatar": "https://profed.example.com/media/a.png"},
                                              {"identity": "o1",
                                               "name": "AMCE",
                                               "handle": "amce_",
                                               "avatar": placeholder_avatar()}]}


def test_an_organization_not_yet_known_as_account_shows_its_profile_name(client, store, organizations):
    member_of_amce(organizations)

    with patch("profed.components.api.c2s.oauth.router.get_app", return_value=APP):
        identities = client.get(f"/oauth/choices/{chosen_in(client)}").json()["identities"]

    assert [(entry["name"], entry["handle"]) for entry in identities] == [("alice", "alice"),
                                                                          ("AMCE Solutions", "amce_")]


def test_an_unknown_choice_is_not_found(client):
    response = client.get("/oauth/choices/nothing")

    assert (response.status_code, response.json()["detail"]) == (404, "unknown_choice")


def choose(client, choice, identity, issued=None):
    with patch("profed.components.api.c2s.oauth.router.issue_code",
               new=issued or AsyncMock(return_value="chosen-code")):
        return client.post("/oauth/choose", data={"choice": choice, "identity": identity})


def test_choosing_the_person_hands_the_code_to_the_application(client, store, organizations):
    member_of_amce(organizations)
    issued = AsyncMock(return_value="chosen-code")

    response = choose(client, chosen_in(client), "person", issued)
    target = urlparse(response.headers["location"])

    assert response.status_code == 303
    assert f"{target.scheme}://{target.netloc}{target.path}" == "https://app.example.com/callback"
    assert parse_qs(target.query) == {"code": ["chosen-code"], "state": ["app-state"]}
    issued.assert_awaited_once_with("abc123", "alice", "the_jwt", None)


def test_choosing_an_organization_names_it_in_the_code(client, store, organizations):
    member_of_amce(organizations)
    issued = AsyncMock(return_value="chosen-code")

    choose(client, chosen_in(client), "o1", issued)

    issued.assert_awaited_once_with("abc123", "alice", "the_jwt", "o1")


def test_an_organization_outside_the_choice_is_refused(client, store, organizations):
    member_of_amce(organizations)
    organizations.rows["o2"] = organization_row("o2", "press_", owner_user="carol")
    issued = AsyncMock(return_value="chosen-code")

    response = choose(client, chosen_in(client), "o2", issued)

    assert (response.status_code, response.json()["detail"]) == (403, "not_permitted")
    issued.assert_not_awaited()


def test_a_choice_is_made_once(client, store, organizations):
    member_of_amce(organizations)
    choice = chosen_in(client)
    choose(client, choice, "person")

    response = choose(client, choice, "person")

    assert (response.status_code, response.json()["detail"]) == (404, "unknown_choice")
    assert store.entries == {}


def test_a_code_for_an_organization_gives_a_token_for_it(client, fake_bus):
    code_entry = {"code": "mycode",
                  "client_id": "abc123",
                  "username": "alice",
                  "id_token": "the_jwt",
                  "expires_at": time.time() + 600,
                  "organization": "o1"}
    with patch("profed.components.api.c2s.oauth.router.get_app", return_value=APP), \
         patch("profed.components.api.c2s.oauth.router.get_code", return_value=code_entry), \
         patch("profed.components.api.c2s.oauth.router.consume_code", new=AsyncMock()):
        access_token = client.post("/oauth/token",
                                   data={"grant_type": "authorization_code",
                                         "code": "mycode",
                                         "client_id": "abc123",
                                         "client_secret": "appsecret"}).json()["access_token"]

    assert fake_bus.topic("oauth_tokens").published == [{"event_type": "issued",
                                                         "object_id": access_token,
                                                         "payload": {"username": "alice",
                                                                     "client_id": "abc123",
                                                                     "organization": "o1"}}]
    assert oauth_projection.get_token(access_token) == {"token": access_token,
                                                        "username": "alice",
                                                        "client_id": "abc123",
                                                        "organization": "o1"}

