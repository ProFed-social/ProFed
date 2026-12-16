# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest
from profed.topics.oidc_provider_topic import validate_oidc_provider_event, validate_oidc_provider_snapshot_item


CONFIGURATION = {"issuer":                   "https://idp.example",
                 "authorization_endpoint":   "https://idp.example/authorize",
                 "token_endpoint":           "https://idp.example/token",
                 "jwks_uri":                 "https://idp.example/jwks",
                 "response_types_supported": ["code"]}

KEYS = {"keys": [{"kty": "EC", "crv": "P-256", "x": "x", "y": "y", "kid": "k1"}]}


def test_a_fetched_configuration_passes_whole():
    assert validate_oidc_provider_event("configuration_fetched", CONFIGURATION) == CONFIGURATION


def test_a_fetched_key_set_passes_whole():
    assert validate_oidc_provider_event("keys_fetched", KEYS) == KEYS


@pytest.mark.parametrize("endpoint", ["issuer", "authorization_endpoint", "token_endpoint", "jwks_uri"])
def test_a_configuration_without_one_of_its_endpoints_is_rejected(endpoint):
    lacking = {name: value for name, value in CONFIGURATION.items() if name != endpoint}

    assert validate_oidc_provider_event("configuration_fetched", lacking) is None


def test_a_configuration_with_an_endpoint_that_is_no_text_is_rejected():
    assert validate_oidc_provider_event("configuration_fetched", {**CONFIGURATION, "jwks_uri": 7}) is None


def test_a_key_set_without_keys_is_rejected():
    assert validate_oidc_provider_event("keys_fetched", {}) is None


def test_a_key_set_whose_keys_are_no_list_is_rejected():
    assert validate_oidc_provider_event("keys_fetched", {"keys": "k1"}) is None


def test_a_key_set_with_a_key_that_is_no_object_is_rejected():
    assert validate_oidc_provider_event("keys_fetched", {"keys": ["k1"]}) is None


def test_an_unknown_verb_is_rejected():
    assert validate_oidc_provider_event("deleted", CONFIGURATION) is None


def test_a_payload_that_is_no_object_is_rejected():
    assert validate_oidc_provider_event("configuration_fetched", "x") is None


def test_a_snapshot_item_carries_both_documents():
    item = {"issuer": "https://idp.example", "configuration": CONFIGURATION, "keys": KEYS}

    assert validate_oidc_provider_snapshot_item(item) == item


def test_a_snapshot_item_may_lack_the_keys():
    item = {"issuer": "https://idp.example", "configuration": CONFIGURATION}

    assert validate_oidc_provider_snapshot_item(item) == item


def test_a_snapshot_item_without_its_issuer_is_rejected():
    assert validate_oidc_provider_snapshot_item({"configuration": CONFIGURATION, "keys": KEYS}) is None


def test_a_snapshot_item_with_a_broken_configuration_is_rejected():
    assert validate_oidc_provider_snapshot_item({"issuer": "https://idp.example", "configuration": {}}) is None


def test_a_snapshot_item_with_a_broken_key_set_is_rejected():
    assert validate_oidc_provider_snapshot_item({"issuer": "https://idp.example", "keys": {"keys": "k1"}}) is None

