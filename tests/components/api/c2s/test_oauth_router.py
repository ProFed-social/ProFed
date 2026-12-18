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

from profed.components.api.c2s.oauth import router as oauth_router_module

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
def client(fake_bus, store):
    return instance()


def authorized(client):
    redirect = AsyncMock(return_value="https://cloud.example.com/authorize")
    with patch("profed.components.api.c2s.oauth.router.get_app", return_value=APP), \
         patch("profed.components.api.c2s.oauth.router.authorization_url", new=redirect):
        client.get("/oauth/authorize"
                   "?response_type=code"
                   "&client_id=abc123"
                   "&redirect_uri=https://app.example.com/callback"
                   "&state=app-state")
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
                                                           "state": "app-state"},
                                                          oauth_router_module.state_ttl())}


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

