# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest

from profed.models.activity_pub.public_key import key_address, public_key_pem


def tobi():
    return "https://gts.example/users/tobi"


@pytest.mark.parametrize("key, address", [({"id": f"{tobi()}#main-key"}, tobi()),
                                          ({"id": f"{tobi()}/main-key"}, f"{tobi()}/main-key"),
                                          ({"id": "https://GTS.example/keys/1#x"}, "https://GTS.example/keys/1"),
                                          ({"id": "https://victim.example/users/alice/main-key"}, tobi()),
                                          ({"id": "http://gts.example/users/tobi/main-key"}, tobi()),
                                          ({"id": 17}, tobi()),
                                          ({}, tobi()),
                                          (None, tobi()),
                                          ("https://gts.example/key", tobi())])
def test_a_key_has_an_address_on_the_server_of_its_actor(key, address):
    assert key_address(tobi(), {"publicKey": key}) == address


@pytest.mark.parametrize("key, pem", [({"publicKeyPem": "PEM"}, "PEM"),
                                      ({"publicKeyPem": ""}, None),
                                      ({"publicKeyPem": ["PEM"]}, None),
                                      ({}, None),
                                      ([{"publicKeyPem": "PEM"}], None),
                                      (None, None)])
def test_only_a_readable_key_counts(key, pem):
    assert public_key_pem({"publicKey": key}) == pem


def test_an_actor_may_come_without_a_key():
    assert (public_key_pem({}), key_address(tobi(), {})) == (None, tobi())

