# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import logging
import time
from datetime import datetime, timezone
from unittest.mock import Mock
import pytest
from authlib.jose import JsonWebKey, jwt
from profed.components.api.c2s.oauth import provider


ISSUER = "https://idp.example"
CLIENT = "profed"
DISCOVERY = f"{ISSUER}/.well-known/openid-configuration"
JWKS = f"{ISSUER}/jwks"
TS = datetime(2026, 1, 1, tzinfo=timezone.utc)


def signing_key(kid):
    return JsonWebKey.generate_key("EC", "P-256", is_private=True, options={"kid": kid})


def signed(key, **claims):
    now = int(time.time())
    return jwt.encode({"alg": "ES256", "kid": key.as_dict()["kid"]},
                      {"iss": ISSUER,
                       "aud": CLIENT,
                       "sub": "alice",
                       "preferred_username": "alice",
                       "iat": now,
                       "exp": now + 300,
                       **claims},
                      key).decode()


def key_set(keys):
    return {"keys": [key.as_dict(is_private=False) for key in keys]}


def configuration():
    return {"issuer": ISSUER,
            "authorization_endpoint": f"{ISSUER}/authorize",
            "token_endpoint": f"{ISSUER}/token",
            "jwks_uri": JWKS}


class IdentityProvider:
    def __init__(self):
        self.keys = [signing_key("k1")]
        self.broken = False
        self.requests = []

    def documents(self):
        return {DISCOVERY: configuration(), JWKS: {"keys": "broken"} if self.broken else key_set(self.keys)}

    async def get(self, url, **kwargs):
        self.requests.append(url)
        return Mock(json=Mock(return_value=self.documents()[url]))


@pytest.fixture(autouse=True)
def nothing_known():
    provider.providers.clear()
    yield
    provider.providers.clear()


@pytest.fixture
def idp(monkeypatch):
    found = IdentityProvider()
    monkeypatch.setattr(provider, "HttpClient", lambda: found)
    return found


def written(fake_bus, verb):
    return [entry for entry in fake_bus.topic("oidc_provider").published if entry["event_type"] == verb]


async def test_a_valid_token_yields_its_claims(fake_bus, idp):
    claims = await provider.claims_of(ISSUER, CLIENT, signed(idp.keys[0]))

    assert claims is not None
    assert claims["preferred_username"] == "alice"


async def test_a_token_for_another_application_is_refused(fake_bus, idp):
    assert await provider.claims_of(ISSUER, CLIENT, signed(idp.keys[0], aud="somebody-else")) is None


async def test_a_token_from_another_issuer_is_refused(fake_bus, idp):
    assert await provider.claims_of(ISSUER, CLIENT, signed(idp.keys[0], iss="https://evil.example")) is None


async def test_an_expired_token_is_refused(fake_bus, idp):
    assert await provider.claims_of(ISSUER, CLIENT, signed(idp.keys[0], exp=int(time.time()) - 60)) is None


async def test_a_token_signed_with_a_key_the_provider_does_not_publish_is_refused(fake_bus, idp):
    assert await provider.claims_of(ISSUER, CLIENT, signed(signing_key("k1"))) is None


async def test_the_reason_for_a_refusal_lands_in_the_log(fake_bus, idp, caplog):
    with caplog.at_level(logging.WARNING):
        await provider.claims_of(ISSUER, CLIENT, signed(idp.keys[0], aud="somebody-else"))

    assert "aud" in caplog.text


async def test_two_logins_fetch_configuration_and_keys_once(fake_bus, idp):
    await provider.claims_of(ISSUER, CLIENT, signed(idp.keys[0]))
    await provider.claims_of(ISSUER, CLIENT, signed(idp.keys[0]))

    assert idp.requests == [DISCOVERY, JWKS]


async def test_the_fetched_documents_go_into_the_topic(fake_bus, idp):
    await provider.claims_of(ISSUER, CLIENT, signed(idp.keys[0]))
    configurations = [(entry["object_id"], entry["payload"]) for entry in written(fake_bus, "configuration_fetched")]
    key_sets = [(entry["object_id"], entry["payload"]) for entry in written(fake_bus, "keys_fetched")]

    assert configurations == [(ISSUER, configuration())]
    assert key_sets == [(ISSUER, key_set(idp.keys))]


async def test_documents_from_the_topic_spare_the_requests(fake_bus, idp):
    fake_bus.topic("oidc_provider").messages = [(1, "configuration_fetched", ISSUER, TS, configuration()),
                                                (2, "keys_fetched", ISSUER, TS, key_set(idp.keys))]
    await provider.rebuild()
    claims = await provider.claims_of(ISSUER, CLIENT, signed(idp.keys[0]))

    assert claims is not None
    assert claims["sub"] == "alice"
    assert idp.requests == []


async def test_the_authorization_endpoint_comes_from_the_topic_too(fake_bus, idp):
    fake_bus.topic("oidc_provider").messages = [(1, "configuration_fetched", ISSUER, TS, configuration())]
    await provider.rebuild()

    assert (await provider.configuration(ISSUER))["authorization_endpoint"] == f"{ISSUER}/authorize"
    assert idp.requests == []


async def test_a_new_signing_key_is_fetched_once(fake_bus, idp):
    await provider.claims_of(ISSUER, CLIENT, signed(idp.keys[0]))
    idp.keys = [signing_key("k2")]

    assert await provider.claims_of(ISSUER, CLIENT, signed(idp.keys[0])) is not None
    assert await provider.claims_of(ISSUER, CLIENT, signed(idp.keys[0])) is not None
    assert idp.requests == [DISCOVERY, JWKS, JWKS]


async def test_a_new_key_set_is_written_to_the_topic(fake_bus, idp):
    await provider.claims_of(ISSUER, CLIENT, signed(idp.keys[0]))
    idp.keys = [signing_key("k2")]
    await provider.claims_of(ISSUER, CLIENT, signed(idp.keys[0]))

    assert [entry["payload"] for entry in written(fake_bus, "keys_fetched")][-1] == key_set(idp.keys)
    assert len(written(fake_bus, "keys_fetched")) == 2


async def test_an_unchanged_key_set_is_not_written_again(fake_bus, idp):
    await provider.claims_of(ISSUER, CLIENT, signed(idp.keys[0]))

    assert await provider.claims_of(ISSUER, CLIENT, signed(signing_key("k9"))) is None
    assert idp.requests == [DISCOVERY, JWKS, JWKS]
    assert len(written(fake_bus, "keys_fetched")) == 1


async def test_instances_that_fetch_the_same_change_write_it_once(fake_bus, idp):
    await provider.claims_of(ISSUER, CLIENT, signed(idp.keys[0]))
    provider.providers.clear()
    await provider.claims_of(ISSUER, CLIENT, signed(idp.keys[0]))
    verbs = [message[1] for message in fake_bus.topic("oidc_provider").messages]

    assert verbs == ["configuration_fetched", "keys_fetched"]


async def test_a_key_set_that_comes_back_is_written_again(fake_bus, idp):
    first = idp.keys
    second = [signing_key("k2")]
    await provider.claims_of(ISSUER, CLIENT, signed(first[0]))
    idp.keys = second
    await provider.claims_of(ISSUER, CLIENT, signed(second[0]))
    idp.keys = first
    await provider.claims_of(ISSUER, CLIENT, signed(first[0]))

    key_sets = [entry["payload"] for entry in written(fake_bus, "keys_fetched")]

    assert key_sets == [key_set(first), key_set(second), key_set(first)]


async def test_keys_another_instance_fetched_spare_the_request(fake_bus, idp):
    await provider.claims_of(ISSUER, CLIENT, signed(idp.keys[0]))
    idp.keys = [idp.keys[0], signing_key("k2")]
    topic = fake_bus.topic("oidc_provider")
    topic.messages.append((len(topic.messages) + 1, "keys_fetched", ISSUER, TS, key_set(idp.keys)))
    await provider.handle_events()

    assert await provider.claims_of(ISSUER, CLIENT, signed(idp.keys[1])) is not None
    assert idp.requests == [DISCOVERY, JWKS]


async def test_a_broken_key_set_is_neither_used_nor_written(fake_bus, idp):
    idp.broken = True

    assert await provider.claims_of(ISSUER, CLIENT, signed(idp.keys[0])) is None
    assert written(fake_bus, "keys_fetched") == []
    assert "keys" not in provider.providers.get(ISSUER, {})

