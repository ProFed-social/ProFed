# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio
import json
import os
import subprocess
import sys

import pytest
from starlette.requests import Request
from starlette.responses import Response
from starlette.testclient import TestClient

from profed import __main__ as main
from profed.__main__ import ReadinessMiddleware, mounted_app
from profed.core.readiness import RETRY_AFTER
from profed.topics import names


async def _served(request: Request) -> Response:
    return Response("served")


def _request() -> Request:
    return Request({"type": "http", "method": "GET", "path": "/", "headers": []})


def _middleware(opened: asyncio.Event) -> ReadinessMiddleware:
    async def _app(scope, receive, send) -> None:
        pass

    return ReadinessMiddleware(_app, opened=opened)


@pytest.mark.asyncio
async def test_an_open_barrier_lets_the_request_through():
    opened = asyncio.Event()
    opened.set()

    response = await _middleware(opened).dispatch(_request(), _served)

    assert bytes(response.body) == b"served"


@pytest.mark.asyncio
async def test_a_closed_barrier_answers_that_we_are_not_ready_yet():
    response = await _middleware(asyncio.Event()).dispatch(_request(), _served)

    assert response.status_code == 503
    assert response.headers["Retry-After"] == RETRY_AFTER
    assert json.loads(bytes(response.body)) == {"detail": "not ready"}


@pytest.mark.asyncio
async def test_a_closed_barrier_does_not_reach_the_application():
    reached = []

    async def _reaching(request: Request) -> Response:
        reached.append(request)

        return Response("served")

    await _middleware(asyncio.Event()).dispatch(_request(), _reaching)

    assert reached == []


HTTPS = {"x-forwarded-proto": "https"}


async def _mount(app, config) -> None:
    @app.get("/ping")
    async def ping():
        return {"pong": True}


@pytest.mark.asyncio
async def test_the_mounted_app_answers_503_until_the_barrier_opens():
    opened = asyncio.Event()
    app = await mounted_app({"example": _mount}, {}, "", opened)

    with TestClient(app) as client:
        assert client.get("/ping", headers=HTTPS).status_code == 503

        opened.set()

        answer = client.get("/ping", headers=HTTPS)

    assert answer.status_code == 200
    assert answer.json() == {"pong": True}


@pytest.mark.asyncio
async def test_the_mounted_app_still_demands_the_proxy_token():
    opened = asyncio.Event()
    opened.set()
    app = await mounted_app({"example": _mount}, {}, "secret", opened)

    with TestClient(app) as client:
        assert client.get("/ping", headers=HTTPS).status_code == 403


def test_the_process_waits_for_the_web_server_and_the_tickers():
    start = """
import runpy
import profed.core.component_manager as manager
manager.run = lambda cfg, init, services: print(*(service.__name__ for service in services))
runpy.run_module("profed", run_name="__main__")
"""
    started = subprocess.run([sys.executable, "-c", start],
                             capture_output=True,
                             check=True,
                             env={**os.environ, "PYTHONPATH": os.pathsep.join(sys.path)},
                             text=True)

    assert started.stdout.split() == ["web_service", "tickers"]


@pytest.mark.asyncio
async def test_the_tickers_run_for_every_topic(monkeypatch):
    seen = []

    async def recorded(topic_names):
        seen.append(topic_names)

    monkeypatch.setattr(main, "run_tickers", recorded)
    await main.tickers(None)

    assert seen == [names()]

