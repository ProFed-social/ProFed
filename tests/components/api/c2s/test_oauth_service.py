# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from unittest.mock import AsyncMock, Mock
from urllib.parse import parse_qs, urlparse

import pytest

from profed.components.api.c2s.oauth import provider, service


ISSUER = "https://idp.example"
CONFIGURATION = {"issuer": ISSUER,
                 "authorization_endpoint": f"{ISSUER}/login/authorize",
                 "token_endpoint": f"{ISSUER}/login/token",
                 "jwks_uri": f"{ISSUER}/jwks"}


@pytest.fixture
def known(monkeypatch):
    monkeypatch.setitem(provider.providers, ISSUER, {"configuration": CONFIGURATION})


@pytest.fixture
def requests(monkeypatch):
    client = Mock(get=AsyncMock(side_effect=AssertionError("discovery asked again")),
                  post=AsyncMock(return_value=Mock(json=Mock(return_value={"id_token": "the_jwt"}))))
    monkeypatch.setattr(service, "HttpClient", lambda: client)
    monkeypatch.setattr(provider, "HttpClient", lambda: client)
    return client


async def test_the_login_goes_to_the_known_authorization_endpoint(known, requests):
    location = urlparse(await service.authorization_url(ISSUER, "profed", "https://profed.example/cb", "s1"))

    assert f"{location.scheme}://{location.netloc}{location.path}" == f"{ISSUER}/login/authorize"
    assert parse_qs(location.query)["state"] == ["s1"]


async def test_the_code_goes_to_the_known_token_endpoint(known, requests):
    tokens = await service.exchange_code(ISSUER, "profed", "secret", "https://profed.example/cb", "nc_code")

    assert tokens == {"id_token": "the_jwt"}
    assert requests.post.await_args.args == (f"{ISSUER}/login/token",)


async def test_a_code_for_a_person_names_no_organization(fake_bus):
    code = await service.issue_code("app", "alice", "the_jwt")

    [issued] = fake_bus.topic("oauth_codes").published
    assert (issued["object_id"], "organization" in issued["payload"]) == (code, False)


async def test_a_code_names_the_chosen_organization(fake_bus):
    await service.issue_code("app", "alice", "the_jwt", "o1")
    [issued] = fake_bus.topic("oauth_codes").published
    named = {key: issued["payload"][key] for key in ("client_id", "username", "organization")}

    assert named == {"client_id": "app", "username": "alice", "organization": "o1"}


async def test_a_token_tells_what_it_was_issued_with(fake_bus):
    token, entry = await service.issue_token("app", "alice", "o1", "t-alice")

    assert fake_bus.topic("oauth_tokens").published == [{"event_type": "issued", "object_id": token, "payload": entry}]
    assert entry == {"username": "alice", "client_id": "app", "organization": "o1", "via": "t-alice"}

