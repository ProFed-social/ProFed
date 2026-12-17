# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import importlib
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from profed.components.api.c2s.shared.auth import current_user


def searching(version: str) -> TestClient:
    module = importlib.import_module(f"profed.components.api.c2s.{version}.search.router")
    app = FastAPI()
    module.init({})
    app.include_router(module.router, prefix="")
    app.dependency_overrides[current_user] = lambda: {"sub": "christof"}
    return TestClient(app)


@pytest.fixture
def client():
    return searching("v1")


def actor() -> dict:
    return {"id": "https://mastodon.social/users/alice", "type": "Person", "name": "Alice"}


def row() -> dict:
    return {"account_id": 123456,
            "acct": "alice@mastodon.social",
            "actor_url": "https://mastodon.social/users/alice",
            "actor_data": actor(),
            "last_webfinger_at": "2026-04-28T12:00:00+00:00"}


def test_search_without_resolve_returns_empty(client):
    response = client.get("/search?q=@alice@mastodon.social")

    assert response.status_code == 200
    assert response.json() == {}


def test_search_non_acct_returns_empty(client):
    response = client.get("/search?q=python&resolve=true")

    assert response.status_code == 200
    assert response.json() == {}


def test_search_with_resolve_returns_account(client):
    with patch("profed.components.api.c2s.shared.search.resolvers.accounts.lookup_by_acct",
               AsyncMock(return_value=row())):
        response = client.get("/search?q=@alice@mastodon.social&resolve=true")

    assert response.status_code == 200
    assert [account["acct"] for account in response.json()["accounts"]] == ["alice@mastodon.social"]


@pytest.mark.parametrize("version", ["v1", "v2"])
def test_search_type_filter_limits_resolvers(version):
    with patch("profed.components.api.c2s.shared.search.resolvers.accounts.lookup_by_acct",
               AsyncMock(return_value=row())):
        response = searching(version).get("/search?q=@alice@mastodon.social&resolve=true&type=statuses")

    assert response.status_code == 200
    assert response.json() == {}


@pytest.mark.parametrize("version", ["v1", "v2"])
def test_search_looks_statuses_up_as_the_signed_in_user(version):
    with patch("profed.components.api.c2s.shared.search.resolvers.statuses.resolve",
               AsyncMock(return_value={})) as resolved:
        searching(version).get("/search?q=https://r.example/notes/1&type=statuses")

    assert resolved.await_args_list[0].kwargs["viewer"] == "https://example.com/actors/christof"

