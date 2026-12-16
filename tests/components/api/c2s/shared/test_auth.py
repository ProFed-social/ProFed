# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest
from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials
from profed.components.api.c2s.oauth import projection
from profed.components.api.c2s.shared import auth
from profed.http.client import HttpClient


def bearer(token):
    return HTTPAuthorizationCredentials(scheme="Bearer", credentials=token)


@pytest.fixture(autouse=True)
def one_token(monkeypatch):
    monkeypatch.setitem(projection._tokens, "t-alice", {"token": "t-alice", "username": "alice", "client_id": "app"})


@pytest.fixture(autouse=True)
def nobody_is_asked(monkeypatch):
    async def refused(*args, **kwargs):
        raise AssertionError("an outgoing request while checking a token")
    monkeypatch.setattr(HttpClient, "request", refused)


async def test_a_known_token_names_its_user():
    assert await auth.current_user(bearer("t-alice")) == {"preferred_username": "alice", "sub": "alice"}


async def test_an_unknown_token_is_refused_without_asking_anybody():
    with pytest.raises(HTTPException) as refused:
        await auth.current_user(bearer("eyJhbGciOiJFUzI1NiJ9.e30.c2ln"))

    assert refused.value.status_code == 401


async def test_an_unknown_token_leaves_an_optional_user_anonymous():
    assert await auth.current_user_optional(bearer("eyJhbGciOiJFUzI1NiJ9.e30.c2ln")) is None


async def test_without_a_token_an_optional_user_is_anonymous():
    assert await auth.current_user_optional(None) is None


async def test_a_known_token_names_an_optional_user():
    assert await auth.current_user_optional(bearer("t-alice")) == {"preferred_username": "alice", "sub": "alice"}

