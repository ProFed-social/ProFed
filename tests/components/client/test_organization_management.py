# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from functools import cache
from urllib.parse import urlencode

import httpx
from bs4 import BeautifulSoup
from fastapi import FastAPI

from profed.components.client import auth, errors, organization_management, templating
from profed.models.mastodon import placeholder_avatar


@cache
def rendering():
    return templating.build_environment(templating.standard_templates(), None)


def one(node, selector: str):
    [found] = node.select(selector)
    return found


def answer(status_code: int, payload=None) -> httpx.Response:
    return httpx.Response(status_code, json=payload, request=httpx.Request("GET", "https://test.local/api"))


def person(username: str, role: str, name: str = "", avatar: str = "") -> dict:
    return {"username": username, "role": role, "name": name or username, "avatar": avatar or placeholder_avatar()}


def details(rights=("edit", "manage", "dispose"), **changes) -> dict:
    return {"id": "o1",
            "handle": "amce_",
            "owner": {"user": "alice"},
            "avatar": placeholder_avatar(),
            "profile": {"name": "AMCE"},
            "my_roles": [],
            "rights": list(rights),
            **({"roles": [person("bob", "member", "Bob", "https://test.local/media/bob.png"),
                          person("carol", "manager"),
                          person("dave", "member")],
                "offer": None,
                "suborganizations": [{"id": "o2",
                                      "handle": "press.amce_",
                                      "name": "Press",
                                      "avatar": placeholder_avatar()}]}
               if "manage" in rights else
               {}),
            **changes}


class Api:
    def __init__(self, responses: dict):
        self.responses = responses
        self.calls = []

    async def get(self, path, **kwargs):
        return self.matched("GET", path, kwargs)

    async def post(self, path, **kwargs):
        return self.matched("POST", path, kwargs)

    async def request(self, method, path, **kwargs):
        return self.matched(method, path, kwargs)

    def matched(self, method: str, path: str, kwargs: dict) -> httpx.Response:
        self.calls.append((method, path, kwargs))
        return self.responses.get((method, path), answer(404))


def shown(organization: dict) -> dict:
    return {("GET", "/api/profed/organizations/o1"): answer(200, organization)}


def client(monkeypatch, responses: dict):
    api = Api(responses)

    async def signed_in(request):
        return {"username": "alice", "acct": "alice", "token": "t-alice"}

    monkeypatch.setattr(organization_management, "api_client", lambda: api)
    monkeypatch.setattr("profed.components.client.organization_editor.api_client", lambda: api)
    monkeypatch.setattr(organization_management, "environment", rendering)
    monkeypatch.setattr(errors, "environment", rendering)
    monkeypatch.setattr(auth, "current_user_optional", signed_in)
    app = FastAPI()
    errors.mount(app)
    app.include_router(organization_management.router)
    return app, api


async def requested(app: FastAPI, method: str, path: str, form=None) -> httpx.Response:
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://test.local") as http:
        return await http.request(method,
                                  path,
                                  content=urlencode(form) if form is not None else None,
                                  headers={"content-type": "application/x-www-form-urlencoded"} if form else {})


async def page(monkeypatch, organization: dict, path: str = "/organizations/o1/manage") -> BeautifulSoup:
    app, api = client(monkeypatch, shown(organization))
    return BeautifulSoup((await requested(app, "GET", path)).text, "html.parser")


def headings(soup: BeautifulSoup) -> list[str]:
    return [heading.get_text() for heading in soup.select(".organization-manage h2")]


async def test_the_owner_sees_everything(monkeypatch):
    soup = await page(monkeypatch, details())

    assert headings(soup) == ["Members", "Managers", "Suborganizations", "Hand over", "Delete"]
    assert one(soup, ".organization-owner").get_text().strip() == "Owned by @alice"


async def test_a_manager_sees_the_lists_but_cannot_dispose(monkeypatch):
    assert headings(await page(monkeypatch, details(("manage",)))) == ["Members", "Managers", "Suborganizations"]


async def test_a_moderator_only_hands_over_or_deletes(monkeypatch):
    assert headings(await page(monkeypatch, details(("dispose",)))) == ["Hand over", "Delete"]


async def test_members_alone_manage_nothing(monkeypatch):
    app, api = client(monkeypatch, shown(details(("edit",))))

    response = await requested(app, "GET", "/organizations/o1/manage")

    assert response.status_code == 403
    assert "You cannot manage this organization" in response.text


async def test_every_person_shows_its_face_and_can_be_removed(monkeypatch):
    soup = await page(monkeypatch, details())
    members = soup.select(".organization-list.members .organization-entry")

    assert [one(entry, ".identity-name").get_text() for entry in members] == ["Bob", "dave"]
    assert one(members[0], "img.avatar")["src"] == "https://test.local/media/bob.png"
    assert [one(entry, "form")["action"] for entry in members] == ["/organizations/o1/roles/member/bob/remove",
                                                                   "/organizations/o1/roles/member/dave/remove"]
    managers = soup.select(".organization-list.managers .organization-entry")

    assert [one(entry, ".acct").get_text() for entry in managers] == ["@carol"]


async def test_members_and_managers_are_added_by_user_name(monkeypatch):
    soup = await page(monkeypatch, details())

    actions = [form["action"] for form in soup.select("form.organization-inline")]

    assert actions[:2] == ["/organizations/o1/roles/member", "/organizations/o1/roles/manager"]


async def test_the_suborganizations_lead_to_their_own_pages(monkeypatch):
    soup = await page(monkeypatch, details())
    [child] = soup.select(".organization-list.suborganizations .organization-entry")

    assert (one(child, ".acct").get_text(), one(child, "a")["href"]) == ("@press.amce_", "/organizations/o2/manage")
    assert one(soup, "form[action='/organizations/o1/suborganizations'] .organization-hint").get_text() == (
        "The handle continues with the one of this organization: press becomes @press.amce_.")


async def test_an_open_offer_can_be_withdrawn(monkeypatch):
    offer = {"offer": "f1", "recipient": "erin", "initiator": "alice"}
    soup = await page(monkeypatch, details(offer=offer))

    assert one(soup, ".organization-offer-open").get_text().startswith("Offered to @erin.")
    assert soup.select("form[action='/organizations/o1/transfer/withdraw']") != []
    assert soup.select("form[action='/organizations/o1/transfer']") == []


async def test_a_suborganization_is_not_handed_over_on_its_own(monkeypatch):
    soup = await page(monkeypatch, details(owner={"organization": "o0", "handle": "group_"}))

    assert one(soup, ".organization-owner").get_text().strip() == "Part of @group_"
    assert soup.select("form[action='/organizations/o1/transfer']") == []


async def test_deleting_asks_for_confirmation_on_the_page(monkeypatch):
    soup = await page(monkeypatch, details())
    danger = one(soup, "details.organization-danger")

    assert not danger.has_attr("open")
    assert one(danger, "form")["action"] == "/organizations/o1/delete"
    assert "together with all its suborganizations" in danger.get_text()


async def test_a_change_is_announced(monkeypatch):
    soup = await page(monkeypatch, details(), "/organizations/o1/manage?saved=1")

    assert one(soup, ".organizations-notice").get_text() == "Saved. The page shows the change in a moment."


async def test_a_new_suborganization_is_announced(monkeypatch):
    soup = await page(monkeypatch, details(), "/organizations/o1/manage?founded=lab.amce_")

    assert one(soup, ".organizations-notice").get_text() == "@lab.amce_ is being set up and shows up here in a moment."


async def test_adding_a_member_asks_the_api(monkeypatch):
    app, api = client(monkeypatch, {("PUT", "/api/profed/organizations/o1/roles/erin/member"): answer(202, {})})

    response = await requested(app, "POST", "/organizations/o1/roles/member", {"username": " @erin "})

    assert (response.status_code, response.headers["location"]) == (303, "/organizations/o1/manage?saved=1")
    assert api.calls == [("PUT", "/api/profed/organizations/o1/roles/erin/member", {"token": "t-alice"})]


async def test_an_unknown_person_is_explained(monkeypatch):
    unknown = answer(404, {"detail": "unknown_user"})
    app, api = client(monkeypatch,
                      {**shown(details()), ("PUT", "/api/profed/organizations/o1/roles/zoe/manager"): unknown})

    response = await requested(app, "POST", "/organizations/o1/roles/manager", {"username": "zoe"})
    soup = BeautifulSoup(response.text, "html.parser")

    assert response.status_code == 404
    assert one(soup, ".inline-error").get_text() == "There is no person with that user name on this instance."
    assert headings(soup)[0] == "Members"


async def test_removing_a_manager_asks_the_api(monkeypatch):
    app, api = client(monkeypatch, {("DELETE", "/api/profed/organizations/o1/roles/carol/manager"): answer(202, {})})

    response = await requested(app, "POST", "/organizations/o1/roles/manager/carol/remove")

    assert response.headers["location"] == "/organizations/o1/manage?saved=1"
    assert api.calls[0][:2] == ("DELETE", "/api/profed/organizations/o1/roles/carol/manager")


async def test_a_suborganization_names_its_parent(monkeypatch):
    app, api = client(monkeypatch,
                      {("POST", "/api/profed/organizations"): answer(202, {"id": "o3", "handle": "lab.amce_"})})

    response = await requested(app,
                               "POST",
                               "/organizations/o1/suborganizations",
                               {"name": "lab", "display_name": "Lab"})

    assert response.headers["location"] == "/organizations/o1/manage?founded=lab.amce_"
    assert api.calls == [("POST",
                          "/api/profed/organizations",
                          {"data": {"name": "lab", "display_name": "Lab", "parent": "o1"}, "token": "t-alice"})]


async def test_a_taken_suborganization_handle_is_explained(monkeypatch):
    app, api = client(monkeypatch,
                      {**shown(details()),
                       ("POST", "/api/profed/organizations"): answer(409, {"detail": "name_taken"})})

    response = await requested(app,
                               "POST",
                               "/organizations/o1/suborganizations",
                               {"name": "press", "display_name": "P"})

    assert response.status_code == 409
    assert "This handle is taken." in response.text


async def test_handing_over_offers_to_the_person(monkeypatch):
    app, api = client(monkeypatch, {("POST", "/api/profed/organizations/o1/transfer"): answer(202, {"offer": "f2"})})

    response = await requested(app, "POST", "/organizations/o1/transfer", {"username": "erin"})

    assert response.headers["location"] == "/organizations/o1/manage?saved=1"
    assert api.calls == [("POST",
                          "/api/profed/organizations/o1/transfer",
                          {"data": {"to": "erin"}, "token": "t-alice"})]


async def test_handing_over_to_the_owner_is_explained(monkeypatch):
    owned = answer(422, {"detail": "already_owner"})
    app, api = client(monkeypatch, {**shown(details()), ("POST", "/api/profed/organizations/o1/transfer"): owned})

    response = await requested(app, "POST", "/organizations/o1/transfer", {"username": "alice"})

    assert (response.status_code, "That person owns this organization already." in response.text) == (422, True)


async def test_withdrawing_the_offer_asks_the_api(monkeypatch):
    app, api = client(monkeypatch, {("DELETE", "/api/profed/organizations/o1/transfer"): answer(202, {})})

    response = await requested(app, "POST", "/organizations/o1/transfer/withdraw")

    assert (response.status_code, api.calls[0][:2]) == (303, ("DELETE", "/api/profed/organizations/o1/transfer"))


async def test_deleting_leaves_for_the_list(monkeypatch):
    app, api = client(monkeypatch, {**shown(details()), ("DELETE", "/api/profed/organizations/o1"): answer(202, {})})

    response = await requested(app, "POST", "/organizations/o1/delete")

    assert response.headers["location"] == "/organizations?deleted=amce_"
    assert ("DELETE", "/api/profed/organizations/o1", {"token": "t-alice"}) in api.calls


async def test_an_unexpected_failure_is_an_error_page(monkeypatch):
    app, api = client(monkeypatch, {("DELETE", "/api/profed/organizations/o1/transfer"): answer(500, {})})

    response = await requested(app, "POST", "/organizations/o1/transfer/withdraw")

    assert (response.status_code, "Something went wrong" in response.text) == (500, True)

