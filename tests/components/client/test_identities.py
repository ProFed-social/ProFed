# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from functools import cache
from urllib.parse import urlencode

import httpx
from bs4 import BeautifulSoup
from fastapi import FastAPI

from profed.components.client import auth, errors, identities, templating
from profed.models.mastodon import placeholder_avatar


@cache
def rendering():
    return templating.build_environment(templating.standard_templates(), None)


def one(node, selector: str):
    [found] = node.select(selector)
    return found


def answer(status_code: int, payload=None) -> httpx.Response:
    return httpx.Response(status_code, json=payload, request=httpx.Request("GET", "https://test.local/api"))


class Api:
    def __init__(self, responses: dict):
        self.responses = responses
        self.calls = []

    async def get(self, path, **kwargs):
        return self.matched("GET", path, kwargs)

    async def post(self, path, **kwargs):
        return self.matched("POST", path, kwargs)

    def matched(self, method: str, path: str, kwargs: dict) -> httpx.Response:
        self.calls.append((method, path, kwargs))
        return self.responses.get((method, path, kwargs.get("token")), answer(404))


def alice() -> dict:
    return {"username": "alice", "acct": "alice", "display_name": "Alice", "token": "t-alice"}


def acting_for_amce() -> dict:
    return {"username": "amce_",
            "acct": "amce_",
            "display_name": "AMCE",
            "token": "t-amce",
            "acting": "o1",
            "person": {"username": "alice", "acct": "alice", "token": "t-alice"}}


def credentials(username: str, name: str, token: str) -> dict:
    return {("GET", "/api/v1/accounts/verify_credentials", token): answer(200, {"username": username,
                                                                                "acct": username,
                                                                                "display_name": name,
                                                                                "avatar": None}),
            ("GET", "/api/profed/reactions/history", token): answer(200, {"counts": [], "last_toned": None})}


def client(monkeypatch, session: dict, responses: dict):
    api = Api(responses)
    saved = []

    async def signed_in(request):
        return session

    async def save(request, value):
        saved.append(value)

    monkeypatch.setattr(identities, "api_client", lambda: api)
    monkeypatch.setattr(auth, "api_client", lambda: api)
    monkeypatch.setattr(identities, "save_session", save)
    monkeypatch.setattr(identities, "environment", rendering)
    monkeypatch.setattr(errors, "environment", rendering)
    monkeypatch.setattr(auth, "current_user_optional", signed_in)
    app = FastAPI()
    errors.mount(app)
    app.include_router(identities.router)
    return app, api, saved


async def requested(app: FastAPI, method: str, path: str, form=None) -> httpx.Response:
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://test.local") as http:
        return await http.request(method,
                                  path,
                                  content=urlencode(form) if form is not None else None,
                                  headers={"content-type": "application/x-www-form-urlencoded"} if form else {})


def identity(identity: str, name: str, handle: str, avatar: str, active: bool = False) -> dict:
    return {"identity": identity, "name": name, "handle": handle, "avatar": avatar, "active": active}


def listed() -> list:
    return [identity("person", "Alice", "alice", placeholder_avatar(), True),
            identity("o1", "AMCE", "amce_", "https://test.local/media/amce.png"),
            identity("o2", "Press", "press.amce_", placeholder_avatar())]


def token_for(organization_id: str, issued: str) -> dict:
    def path() -> str:
        return f"/api/profed/organizations/{organization_id}/token"

    return {("POST", path(), "t-alice"): answer(200, {"access_token": issued})}


async def test_the_menu_offers_the_other_identities_with_their_faces(monkeypatch):
    app, api, saved = client(monkeypatch,
                             alice(),
                             {("GET", "/api/profed/identities", "t-alice"): answer(200, listed())})

    shown = BeautifulSoup((await requested(app, "GET", "/identities")).text, "html.parser")
    choices = shown.select("form.identity-switch")
    targets = [(form["action"], one(form, "input[name=identity]")["value"]) for form in choices]

    assert targets == [("/identities", "o1"), ("/identities", "o2")]
    assert [one(form, ".identity-name").get_text() for form in choices] == ["AMCE", "Press"]
    assert [one(form, ".acct").get_text() for form in choices] == ["@amce_", "@press.amce_"]
    assert one(choices[0], "img.avatar")["src"] == "https://test.local/media/amce.png"
    assert one(choices[1], ".avatar-fallback").get_text() == "PR"


async def test_a_person_alone_gets_no_list(monkeypatch):
    app, api, saved = client(monkeypatch,
                             alice(),
                             {("GET", "/api/profed/identities", "t-alice"): answer(200, listed()[:1])})

    assert (await requested(app, "GET", "/identities")).text.strip() == ""


async def test_acting_for_an_organization_asks_for_its_token(monkeypatch):
    app, api, saved = client(monkeypatch,
                             alice(),
                             {**token_for("o1", "t-amce"), **credentials("amce_", "AMCE", "t-amce")})

    response = await requested(app, "POST", "/identities", {"identity": "o1"})

    assert (response.status_code, response.headers["location"]) == (303, "/")
    assert saved == [{"username": "amce_",
                      "acct": "amce_",
                      "display_name": "AMCE",
                      "avatar": None,
                      "token": "t-amce",
                      "posting": {"visibility": "public", "language": ""},
                      "reactions": {},
                      "tone": "",
                      "person": {"username": "alice", "acct": "alice", "token": "t-alice"},
                      "acting": "o1"}]
    assert ("POST", "/oauth/revoke") not in [(method, path) for method, path, kwargs in api.calls]


async def test_back_to_the_person_ends_the_token_of_the_organization(monkeypatch):
    app, api, saved = client(monkeypatch, acting_for_amce(), credentials("alice", "Alice", "t-alice"))

    await requested(app, "POST", "/identities", {"identity": "person"})
    [session] = saved

    assert (session["username"], session["token"], "person" in session, "acting" in session) == ("alice",
                                                                                                 "t-alice",
                                                                                                 False,
                                                                                                 False)
    assert ("POST", "/oauth/revoke", {"data": {"token": "t-amce"}}) in api.calls


async def test_from_one_organization_to_another_uses_the_person(monkeypatch):
    app, api, saved = client(monkeypatch,
                             acting_for_amce(),
                             {**token_for("o2", "t-press"), **credentials("press.amce_", "Press", "t-press")})

    await requested(app, "POST", "/identities", {"identity": "o2"})

    assert (saved[0]["acting"], saved[0]["token"], saved[0]["person"]["token"]) == ("o2", "t-press", "t-alice")
    assert ("POST", "/oauth/revoke", {"data": {"token": "t-amce"}}) in api.calls


async def test_an_organization_one_may_not_act_for_is_refused(monkeypatch):
    app, api, saved = client(monkeypatch,
                             alice(),
                             {("POST", "/api/profed/organizations/o1/token", "t-alice"): answer(403, {"detail": "x"})})

    response = await requested(app, "POST", "/identities", {"identity": "o1"})

    assert response.status_code == 403
    assert "You cannot act for this organization" in response.text
    assert saved == []


async def test_a_failing_switch_keeps_the_current_organization(monkeypatch):
    app, api, saved = client(monkeypatch,
                             acting_for_amce(),
                             {("POST", "/api/profed/organizations/o2/token", "t-alice"): answer(403, {"detail": "x"})})

    await requested(app, "POST", "/identities", {"identity": "o2"})

    assert saved == []
    assert ("POST", "/oauth/revoke") not in [(method, path) for method, path, kwargs in api.calls]

