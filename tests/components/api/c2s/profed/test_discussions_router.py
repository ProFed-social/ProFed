# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest
from unittest.mock import AsyncMock, Mock, patch
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.routing import Match
from profed.components.api.c2s import profed
from profed.components.api.c2s.shared.auth import current_user
from profed.components.api.c2s.profed.discussions import router as discussions_module


CLAIMS = {"preferred_username": "alice", "sub": "alice"}

NODES = [{"status": {"id": "4"}, "replies": [{"status": {"id": "5"}, "replies": []}]}]


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(discussions_module, "actor_url_from_username", lambda username: f"https://x/actors/{username}")
    app = FastAPI()
    app.include_router(discussions_module.router)
    app.dependency_overrides[current_user] = lambda: CLAIMS
    return TestClient(app)


def _store(row):
    return patch("profed.components.api.c2s.shared.statuses.as_objects.storage",
                 AsyncMock(return_value=Mock(get=AsyncMock(return_value=row))))


def _service(nodes):
    return patch.object(discussions_module.service, "discussion", AsyncMock(return_value=nodes))


def test_the_discussion_of_a_post_comes_back_as_a_tree(client):
    with _store({"url": "https://r/4", "visible": True}), _service(NODES):
        response = client.get("/statuses/4/discussion")

    assert response.status_code == 200
    assert response.json() == NODES


def test_the_service_gets_the_url_of_the_post_and_the_reader(client):
    with _store({"url": "https://r/4", "visible": True}), _service(NODES) as discussion:
        client.get("/statuses/4/discussion")

    discussion.assert_awaited_once_with("https://r/4", "https://x/actors/alice")


def test_an_unknown_post_is_not_found(client):
    with _store(None), _service(NODES):
        assert client.get("/statuses/4/discussion").status_code == 404


def test_a_post_that_is_not_a_number_is_not_found(client):
    with _store({"url": "https://r/4", "visible": True}), _service(NODES) as discussion:
        assert client.get("/statuses/abc/discussion").status_code == 404

    discussion.assert_not_awaited()


def test_a_post_the_reader_may_not_see_is_refused(client):
    with _store({"url": "https://r/4", "visible": False}), _service(NODES) as discussion:
        assert client.get("/statuses/4/discussion").status_code == 403

    discussion.assert_not_awaited()


def test_a_discussion_without_anything_visible_is_not_found(client):
    with _store({"url": "https://r/4", "visible": True}), _service([]):
        assert client.get("/statuses/4/discussion").status_code == 404


def test_a_token_without_a_user_is_refused(monkeypatch):
    monkeypatch.setattr(discussions_module, "actor_url_from_username", lambda username: "unused")
    app = FastAPI()
    app.include_router(discussions_module.router)
    app.dependency_overrides[current_user] = lambda: {}

    with _store({"url": "https://r/4", "visible": True}), _service(NODES):
        assert TestClient(app).get("/statuses/4/discussion").status_code == 401


def _handles(deactivate, path):
    discussions_module.init({})
    app = FastAPI()
    profed.mount_routers(app, deactivate)
    scope = {"type": "http", "method": "GET", "path": path, "path_params": {}, "root_path": "", "headers": []}
    return any(route.matches(scope)[0] != Match.NONE for route in app.routes)


def test_the_discussion_is_mounted_under_the_profed_prefix():
    assert _handles([], "/profed/statuses/4/discussion") is True


def test_the_discussion_can_be_deactivated():
    assert _handles(["discussions"], "/profed/statuses/4/discussion") is False

