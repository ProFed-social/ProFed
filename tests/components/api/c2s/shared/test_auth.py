# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials

from profed.components.api.c2s.oauth import projection
from profed.components.api.c2s.shared import auth
from profed.components.api.c2s.shared.organizations import storage as organizations_storage
from profed.http.client import HttpClient

from _fakes import FakeOrganizations, organization_row


def bearer(token):
    return HTTPAuthorizationCredentials(scheme="Bearer", credentials=token)


def alice_for_amce() -> dict:
    return {"preferred_username": "amce_", "sub": "amce_", "person": "alice", "organization": "o1"}


@pytest.fixture
def tokens(monkeypatch):
    known = {"t-alice": {"token": "t-alice", "username": "alice", "client_id": "app"}}
    monkeypatch.setattr(projection, "get_token", known.get)
    return known


@pytest.fixture
def organizations(monkeypatch):
    held = FakeOrganizations([organization_row(owner_user="carol")])
    monkeypatch.setattr(organizations_storage, "storage", AsyncMock(return_value=held))
    return held


@pytest.fixture(autouse=True)
def nobody_is_asked(monkeypatch, tokens, organizations):
    async def refused(*args, **kwargs):
        raise AssertionError("an outgoing request while checking a token")
    monkeypatch.setattr(HttpClient, "request", refused)


def acting_token(tokens, **details):
    tokens["t-amce"] = {"token": "t-amce", "username": "alice", "client_id": "app", "organization": "o1", **details}
    return bearer("t-amce")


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


async def test_a_member_acts_as_the_organization(tokens, organizations):
    organizations.role_rows.add(("o1", "alice", "member"))

    assert await auth.current_user(acting_token(tokens)) == alice_for_amce()


async def test_the_owner_acts_as_the_organization(tokens, organizations):
    organizations.rows["o1"] = organization_row(owner_user="alice")

    assert await auth.current_user(acting_token(tokens)) == alice_for_amce()


async def test_a_manager_alone_does_not_act_as_the_organization(tokens, organizations):
    organizations.role_rows.add(("o1", "alice", "manager"))

    with pytest.raises(HTTPException) as refused:
        await auth.current_user(acting_token(tokens))

    assert refused.value.status_code == 401


async def test_a_token_ends_with_the_membership(tokens, organizations):
    organizations.role_rows.add(("o1", "alice", "member"))
    token = acting_token(tokens)
    organizations.role_rows.clear()

    assert await auth.current_user_optional(token) is None


async def test_a_token_ends_with_the_organization(tokens, organizations):
    organizations.role_rows.add(("o1", "alice", "member"))
    token = acting_token(tokens)
    organizations.rows.clear()

    assert await auth.current_user_optional(token) is None


async def test_a_token_riding_on_another_lives_with_it(tokens, organizations):
    organizations.role_rows.add(("o1", "alice", "member"))
    token = acting_token(tokens, via="t-alice")

    assert await auth.current_user_optional(token) == alice_for_amce()


async def test_a_token_riding_on_another_dies_with_it(tokens, organizations):
    organizations.role_rows.add(("o1", "alice", "member"))
    token = acting_token(tokens, via="t-alice")
    del tokens["t-alice"]

    assert await auth.current_user_optional(token) is None


async def test_the_token_itself_is_at_hand(tokens):
    assert await auth.current_token(bearer("t-alice")) == tokens["t-alice"]


async def test_an_unknown_token_is_not_at_hand():
    with pytest.raises(HTTPException) as refused:
        await auth.current_token(bearer("t-nobody"))

    assert refused.value.status_code == 401


def test_the_person_behind_an_organization_is_named():
    assert auth.person_of(alice_for_amce()) == "alice"


def test_a_person_names_itself():
    assert auth.person_of({"preferred_username": "alice", "sub": "alice"}) == "alice"


def test_acting_for_an_organization_records_the_person():
    assert auth.recorded_person(alice_for_amce()) == {"person": "alice"}


def test_acting_for_oneself_records_nobody_else():
    assert auth.recorded_person({"preferred_username": "alice", "sub": "alice"}) == {}


def test_an_organization_acts_under_its_own_actor_url():
    assert auth.acting_url(alice_for_amce()) == "https://example.com/actors/amce_"


def test_claims_without_a_name_are_refused():
    with pytest.raises(HTTPException) as refused:
        auth.claimed_username({"person": "alice"})

    assert refused.value.status_code == 401


def test_nobody_logged_in_views_as_nobody():
    assert auth.viewer_of(None) is None

