# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from fastapi import FastAPI
from starlette.testclient import TestClient

from profed.components.api import errors
from profed.core.readiness import NotReady


def _app():
    app = FastAPI()
    errors.mount(app)

    @app.get("/api/early")
    async def early():
        raise NotReady("known_accounts storage not initialized")

    @app.get("/api/broken")
    async def broken():
        raise RuntimeError("a real bug")

    return app


def test_a_storage_that_is_not_ready_yet_answers_503(caplog):
    with caplog.at_level("WARNING"):
        response = TestClient(_app(), raise_server_exceptions=False).get("/api/early")

    assert response.status_code == 503
    assert response.json() == {"detail": "not ready"}
    assert "/api/early" in caplog.text


def test_the_answer_asks_the_caller_to_come_back():
    response = TestClient(_app(), raise_server_exceptions=False).get("/api/early")

    assert response.headers["retry-after"] == "5"


def test_the_answer_keeps_the_internals_to_itself():
    response = TestClient(_app(), raise_server_exceptions=False).get("/api/early")

    assert "known_accounts" not in response.text


def test_an_ordinary_bug_is_still_a_server_error():
    response = TestClient(_app(), raise_server_exceptions=False).get("/api/broken")

    assert response.status_code == 500

