# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from functools import cache
from html.parser import HTMLParser
from types import SimpleNamespace

import httpx
from fastapi import FastAPI

from profed.components.client import auth, errors, sign_in_as, templating
from profed.models.mastodon import placeholder_avatar


@cache
def rendering():
    return templating.build_environment(templating.standard_templates(), None)


def answer(status_code: int, **kwargs) -> httpx.Response:
    return httpx.Response(status_code, request=httpx.Request("GET", "https://test.local/oauth"), **kwargs)


def choices() -> dict:
    return {"application": "Tusky",
            "identities": [{"identity": "person",
                            "name": "Alice",
                            "handle": "alice",
                            "avatar": "https://profed.example/media/alice.png"},
                           {"identity": "o1",
                            "name": "AMCE Solutions",
                            "handle": "amce_",
                            "avatar": placeholder_avatar()}]}


def page(monkeypatch, response: httpx.Response) -> tuple[FastAPI, list]:
    asked = []

    async def get(path, **kwargs):
        asked.append(path)
        return response

    async def nobody(request):
        return None

    monkeypatch.setattr(sign_in_as, "api_client", lambda: SimpleNamespace(get=get))
    monkeypatch.setattr(sign_in_as, "environment", rendering)
    monkeypatch.setattr(errors, "environment", rendering)
    monkeypatch.setattr(auth, "current_user_optional", nobody)
    app = FastAPI()
    errors.mount(app)
    app.include_router(sign_in_as.router)
    return app, asked


async def fetched(app: FastAPI, path: str) -> httpx.Response:
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://test.local") as client:
        return await client.get(path)


class Collected(HTMLParser):
    def __init__(self):
        super().__init__()
        self.events = []

    def handle_starttag(self, tag, attrs):
        self.events.append(("start", tag, dict(attrs)))

    def handle_data(self, data):
        self.events.append(("data", data.strip(), {}))


def collected(text: str) -> list:
    parser = Collected()
    parser.feed(text)
    return parser.events


def started(events: list, tag: str, css: str = "") -> list[dict]:
    return [attrs
            for kind, name, attrs in events
            if kind == "start" and name == tag and css in (attrs.get("class") or "").split() + [""]]


def texts(events: list) -> set[str]:
    return {name for kind, name, attrs in events if kind == "data" and name}


def initials(events: list) -> list[str]:
    return [events[index + 1][1]
            for index, (kind, name, attrs) in enumerate(events)
            if kind == "start" and "avatar-fallback" in (attrs.get("class") or "").split()]


async def test_every_identity_shows_name_handle_and_avatar(monkeypatch):
    app, asked = page(monkeypatch, answer(200, json=choices()))

    response = await fetched(app, "/sign-in-as?choice=c1")
    events = collected(response.text)

    assert response.status_code == 200
    assert asked == ["/oauth/choices/c1"]
    assert {"Alice", "@alice", "AMCE Solutions", "@amce_", "Tusky"} <= texts(events)
    assert [attrs["src"] for attrs in started(events, "img", "avatar")] == ["https://profed.example/media/alice.png"]
    assert initials(events) == ["AM"]


async def test_the_choice_goes_to_the_sign_in_itself(monkeypatch):
    app, _ = page(monkeypatch, answer(200, json=choices()))

    events = collected((await fetched(app, "/sign-in-as?choice=c1")).text)
    [form] = started(events, "form", "sign-in-as-choices")
    hidden = [(attrs["name"], attrs["value"]) for attrs in started(events, "input") if attrs.get("type") == "hidden"]

    assert (form["method"], form["action"]) == ("post", "/oauth/choose")
    assert hidden == [("choice", "c1")]
    assert [attrs["value"] for attrs in started(events, "button", "sign-in-as-choice")] == ["person", "o1"]


async def test_an_expired_choice_says_so(monkeypatch):
    app, _ = page(monkeypatch, answer(404, json={"detail": "unknown_choice"}))

    response = await fetched(app, "/sign-in-as?choice=old")

    assert response.status_code == 404
    assert "This sign-in has expired" in response.text


async def test_the_choice_stays_one_path_segment(monkeypatch):
    app, asked = page(monkeypatch, answer(404))

    await fetched(app, "/sign-in-as?choice=a/../b")

    assert asked == ["/oauth/choices/a%2F..%2Fb"]

