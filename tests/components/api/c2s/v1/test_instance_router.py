# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from _fakes import configured
from profed.components.api.c2s.v1.instance import router as instance_module


@pytest.fixture
def client():
    instance_module.init({"status_max_characters": "5000",
                          "title":                 "Test ProFed",
                          "description":           "A test instance",
                          "admin_email":           "admin@example.com"})
    app = FastAPI()
    app.include_router(instance_module.router)
    return TestClient(app)


def test_instance_returns_uri(client):
    with configured({"profed": {"run": "api"}, "api":    {"domain": "example.com"}}):
        response = client.get("/instance")
    assert response.status_code == 200
    assert response.json()["uri"] == "example.com"


def test_instance_returns_title(client):
    with configured({"profed": {"run": "api"}, "api":    {"domain": "example.com"}}):
        response = client.get("/instance")
    assert response.json()["title"] == "Test ProFed"


def test_instance_returns_max_characters(client):
    with configured({"profed": {"run": "api"}, "api":    {"domain": "example.com"}}):
        response = client.get("/instance")
    cfg = response.json()["configuration"]
    assert cfg["statuses"]["max_characters"] == 5000


def test_instance_active_flag_set_after_init():
    instance_module.init({})
    assert instance_module.active is True


def test_custom_emojis_returns_empty_list(client):
    assert client.get("/custom_emojis").json() == []


def test_announcements_returns_empty_list(client):
    assert client.get("/announcements").json() == []


def test_instance_peers_returns_empty_list(client):
    assert client.get("/instance/peers").json() == []


def test_instance_rules_returns_empty_list(client):
    assert client.get("/instance/rules").json() == []


def test_instance_activity_returns_empty_list(client):
    assert client.get("/instance/activity").json() == []

