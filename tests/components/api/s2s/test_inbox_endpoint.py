# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from unittest.mock import AsyncMock
from profed.components.api.s2s.inbox import router as router_module
from profed.components.api.s2s.inbox.router import router as inbox_router


@pytest.fixture
def fake_accept_inbox_activity(monkeypatch):
    fake = AsyncMock()

    monkeypatch.setattr("profed.components.api.s2s.inbox.router.accept_inbox_activity", fake)
    monkeypatch.setattr("profed.components.api.s2s.inbox.router.verified_signer",
                        AsyncMock(return_value="https://remote.example/actors/bob"))
    return fake


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(inbox_router)
    return TestClient(app, raise_server_exceptions=False)


def test_inbox_accepts_valid_activity(client, fake_accept_inbox_activity):
    fake_accept_inbox_activity.return_value = True

    response = client.post("/actors/alice/inbox", json={"type": "Follow", "actor": "https://remote.example/actors/bob"})

    assert response.status_code == 202


def test_inbox_returns_404_for_unknown_actor(client, fake_accept_inbox_activity):
    fake_accept_inbox_activity.return_value = False

    response = client.post("/actors/alice/inbox", json={"type": "Follow", "actor": "https://remote.example/actors/bob"})

    assert response.status_code == 404


def test_inbox_returns_400_for_malformed_activity(client, fake_accept_inbox_activity):
    fake_accept_inbox_activity.side_effect = ValueError("Malformed ActivityPub activity")

    response = client.post("/actors/alice/inbox", json={"actor": "https://remote.example/actors/bob"})

    assert response.status_code == 400


def test_inbox_returns_500_on_internal_error(client, fake_accept_inbox_activity):
    fake_accept_inbox_activity.side_effect = RuntimeError("boom")

    response = client.post("/actors/alice/inbox", json={"type": "Follow", "actor": "https://remote.example/actors/bob"})

    assert response.status_code == 500


def test_inbox_invalid_username(client):
    response = client.post("/actors/alice@example.com/inbox", json={"type": "Follow"})

    assert response.status_code == 422


ANNOUNCE = {"type": "Delete", "actor": "https://remote.example/actors/bob"}


def test_the_instance_inbox_accepts_a_signed_activity(client, fake_accept_inbox_activity):
    assert client.post("/actor/inbox", json=ANNOUNCE).status_code == 202


def test_the_instance_inbox_passes_nothing_on(client, fake_accept_inbox_activity):
    client.post("/actor/inbox", json=ANNOUNCE)

    fake_accept_inbox_activity.assert_not_called()


def test_the_instance_inbox_says_what_it_discarded(client, fake_accept_inbox_activity, caplog):
    with caplog.at_level("INFO"):
        client.post("/actor/inbox", json=ANNOUNCE)

    assert any("Delete" in record.getMessage() for record in caplog.records)


def test_the_instance_inbox_rejects_a_bad_signature(client, monkeypatch):
    monkeypatch.setattr("profed.components.api.s2s.inbox.router.verified_signer", AsyncMock(return_value=None))

    assert client.post("/actor/inbox", json=ANNOUNCE).status_code == 401


def test_the_instance_inbox_rejects_broken_json(client, fake_accept_inbox_activity):
    response = client.post("/actor/inbox", content=b"{not json", headers={"content-type": "application/activity+json"})

    assert response.status_code == 400


@pytest.mark.parametrize("path", ["/actors/alice/inbox", "/actor/inbox"])
@pytest.mark.parametrize("size, status", [(1024 * 1024, 202), (1024 * 1024 + 1, 413)])
def test_an_activity_has_a_limited_size(client, fake_accept_inbox_activity, path, size, status):
    body = b"{\"type\": \"Like\", \"x\": \"" + b"x" * (size - 25) + b"\"}"
    assert len(body) == size

    assert client.post(path, content=body).status_code == status


def test_the_size_can_be_configured(client, fake_accept_inbox_activity, monkeypatch):
    monkeypatch.setitem(router_module.cfg, "inbox_size_limit", 10)

    assert client.post("/actors/alice/inbox", content=b"{\"a\": 1234}").status_code == 413


@pytest.mark.parametrize("path", ["/actors/alice/inbox", "/actor/inbox"])
@pytest.mark.parametrize("body", [b"[]", b"17", b"null", b"\"x\"", b"[" * 1000 + b"]" * 1000])
def test_an_activity_is_an_object(client, fake_accept_inbox_activity, path, body):
    assert client.post(path, content=body).status_code == 400
    fake_accept_inbox_activity.assert_not_awaited()


def test_what_cannot_be_stored_does_not_reach_the_inbox(client, fake_accept_inbox_activity):
    client.post("/actors/alice/inbox", content=b"{\"content\": \"a\\u0000b\\ud800\", \"x\": NaN}")

    assert fake_accept_inbox_activity.await_args_list[0].args[1] == {"content": "ab?", "x": None}

