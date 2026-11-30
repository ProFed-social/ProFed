# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import importlib
import pkgutil
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import APIRouter, FastAPI, HTTPException
from starlette.testclient import TestClient

from profed.components import client
from profed.components.client import auth, errors, templating
from profed.components.client.errors import ClientError, ClientRoute
from profed.components.client.templating import STANDARD_TEMPLATES, build_environment
from profed.core.readiness import NotReady


CLIENT_CFG = {"client": {"client_id": "cid",
                         "client_secret": "csecret",
                         "scope": "read write",
                         "session_ttl": 86400,
                         "cookie_secure": True}}


@pytest.fixture(autouse=True)
def templates():
    templating._instance = build_environment(STANDARD_TEMPLATES, None)
    yield
    templating._reset_environment()


def _app():
    app = FastAPI()
    errors.mount(app)
    app.include_router(auth.router)

    @app.get("/breaks")
    async def breaks():
        raise ClientError(418, "A short title", "A longer explanation.", "/elsewhere")

    @app.get("/breaks-without-retry")
    async def breaks_without_retry():
        raise ClientError(503, "No retry here", "Nothing to try again.")

    @app.get("/api/breaks")
    async def api_breaks():
        raise HTTPException(status_code=418, detail="stays_json")

    return app


def _response(status=200, text=""):
    response = MagicMock()
    response.status_code = status
    response.text = text
    response.json = MagicMock(return_value={})

    return response


def test_a_client_error_becomes_a_readable_page():
    response = TestClient(_app(), raise_server_exceptions=False).get("/breaks")

    assert response.status_code == 418
    assert response.headers["content-type"].startswith("text/html")
    assert "A short title" in response.text
    assert "A longer explanation." in response.text
    assert 'href="/elsewhere"' in response.text


def test_a_client_error_without_a_retry_offers_no_link():
    response = TestClient(_app(), raise_server_exceptions=False).get("/breaks-without-retry")

    assert response.status_code == 503
    assert "Nothing to try again." in response.text
    assert "Try again" not in response.text


def test_the_page_carries_no_detail_json():
    response = TestClient(_app(), raise_server_exceptions=False).get("/breaks")

    assert '"detail"' not in response.text


def test_an_http_exception_still_answers_with_json():
    response = TestClient(_app(), raise_server_exceptions=False).get("/api/breaks")

    assert response.json() == {"detail": "stays_json"}


def test_a_sign_in_link_from_another_session_explains_itself():
    client = TestClient(_app(), raise_server_exceptions=False)
    client.cookies.set("oauth_state", "other")

    with patch("profed.components.client.auth.config", new=lambda: CLIENT_CFG):
        response = client.get("/auth/callback?code=c&state=s", follow_redirects=False)

    assert response.status_code == 400
    assert response.headers["content-type"].startswith("text/html")
    assert "Sign-in failed" in response.text
    assert "cookies are blocked" in response.text


def test_a_failed_token_exchange_explains_itself():
    api = MagicMock()
    api.post = AsyncMock(return_value=_response(400, '{"detail":"invalid_grant"}'))
    client = TestClient(_app(), raise_server_exceptions=False)
    client.cookies.set("oauth_state", "s")

    with patch("profed.components.client.auth.config", new=lambda: CLIENT_CFG), \
         patch("profed.components.client.auth.api_client", return_value=api):
        response = client.get("/auth/callback?code=the-code&state=s", follow_redirects=False)

    assert response.status_code == 502
    assert response.headers["content-type"].startswith("text/html")
    assert "Sign-in failed" in response.text
    assert "signing in again usually works" in response.text
    assert 'href="/login"' in response.text


def _client_app():
    app = FastAPI()
    errors.mount(app)
    router = APIRouter(route_class=ClientRoute)

    @router.get("/missing")
    async def missing():
        raise HTTPException(status_code=404)

    @router.get("/surprise")
    async def surprise():
        raise ValueError("nobody expected this")

    @router.get("/spelled-out")
    async def spelled_out():
        raise ClientError(400, "Bespoke title", "Bespoke message.", "/back")

    app.include_router(router)

    @app.get("/api/plain")
    async def plain():
        raise HTTPException(status_code=404, detail="stays_json")

    return app


def test_a_client_route_answers_an_http_error_with_a_page():
    response = TestClient(_client_app(), raise_server_exceptions=False).get("/missing")

    assert response.status_code == 404
    assert response.headers["content-type"].startswith("text/html")
    assert "Not found" in response.text
    assert '"detail"' not in response.text


def test_a_client_route_answers_an_unexpected_error_with_a_page(caplog):
    with caplog.at_level("ERROR"):
        response = TestClient(_client_app(), raise_server_exceptions=False).get("/surprise")

    assert response.status_code == 500
    assert response.headers["content-type"].startswith("text/html")
    assert "Something went wrong" in response.text
    assert "nobody expected this" not in response.text
    assert "/surprise" in caplog.text


def test_a_client_route_keeps_its_own_wording():
    response = TestClient(_client_app(), raise_server_exceptions=False).get("/spelled-out")

    assert response.status_code == 400
    assert "Bespoke title" in response.text
    assert 'href="/back"' in response.text


def test_a_route_without_the_client_class_still_answers_json():
    response = TestClient(_client_app(), raise_server_exceptions=False).get("/api/plain")

    assert response.json() == {"detail": "stays_json"}


def test_an_htmx_request_gets_a_fragment_not_a_page():
    client = TestClient(_client_app(), raise_server_exceptions=False)

    response = client.get("/missing", headers={"HX-Request": "true"})

    assert response.status_code == 404
    assert "There is nothing at this address" in response.text
    assert "<html" not in response.text
    assert "Not found" not in response.text


def test_a_bad_parameter_on_a_client_page_is_not_a_server_error():
    app = FastAPI()
    errors.mount(app)
    router = APIRouter(route_class=ClientRoute)

    @router.get("/counted")
    async def counted(how_many: int):
        return {"how_many": how_many}

    app.include_router(router)
    response = TestClient(app, raise_server_exceptions=False).get("/counted?how_many=lots")

    assert response.status_code == 400
    assert response.headers["content-type"].startswith("text/html")
    assert "That did not work" in response.text


def test_a_storage_that_is_not_ready_yet_says_so(caplog):
    app = FastAPI()
    errors.mount(app)
    router = APIRouter(route_class=ClientRoute)

    @router.get("/early")
    async def early():
        raise NotReady("known_accounts storage not initialized")

    app.include_router(router)

    with caplog.at_level("WARNING"):
        response = TestClient(app, raise_server_exceptions=False).get("/early")

    assert response.status_code == 503
    assert "Not ready yet" in response.text
    assert "Something went wrong" not in response.text
    assert "known_accounts" not in response.text
    assert "/early" in caplog.text


def test_a_page_the_templates_cannot_render_is_still_html(caplog):
    with patch("profed.components.client.errors.environment", side_effect=RuntimeError("no config yet")), \
         caplog.at_level("ERROR"):
        response = TestClient(_client_app(), raise_server_exceptions=False).get("/missing")

    assert response.status_code == 404
    assert response.headers["content-type"].startswith("text/html")
    assert "Not found" in response.text
    assert "no config yet" not in response.text
    assert "/missing" in caplog.text


def test_a_fragment_the_templates_cannot_render_stays_a_fragment():
    client = TestClient(_client_app(), raise_server_exceptions=False)

    with patch("profed.components.client.errors.environment", side_effect=RuntimeError("no config yet")):
        response = client.get("/missing", headers={"HX-Request": "true"})

    assert response.status_code == 404
    assert "There is nothing at this address" in response.text
    assert "<html" not in response.text


def test_the_last_resort_page_passes_no_markup_through():
    app = FastAPI()
    errors.mount(app)
    router = APIRouter(route_class=ClientRoute)

    @router.get("/tagged")
    async def tagged():
        raise ClientError(400, "Tagged", "<script>alert(1)</script>")

    app.include_router(router)

    with patch("profed.components.client.errors.environment", side_effect=RuntimeError("no config yet")):
        response = TestClient(app, raise_server_exceptions=False).get("/tagged")

    assert "<script>" not in response.text
    assert "&lt;script&gt;" in response.text


def _routers():
    return [(name, module.router)
            for name, module in ((info.name, importlib.import_module(f"profed.components.client.{info.name}"))
                                 for info in pkgutil.iter_modules(client.__path__))
            if hasattr(module, "router")]


@pytest.mark.parametrize("name, router", _routers(), ids=[name for name, _ in _routers()])
def test_every_client_router_answers_errors_in_html(name, router):
    assert router.routes
    assert all(isinstance(route, ClientRoute) for route in router.routes)

