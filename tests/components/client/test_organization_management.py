# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import time
from functools import cache
from urllib.parse import urlencode

import httpx
import pytest
from bs4 import BeautifulSoup
from fastapi import FastAPI

from profed.components.client import auth, errors, organization_management, templating
from profed.models.mastodon import placeholder_avatar

from _fakes import configured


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


def details(rights=("edit", "manage", "rename", "dispose"), **changes) -> dict:
    return {"id": "o1",
            "handle": "amce_",
            "segment": "amce",
            "name_lock_days": 365.0,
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


def alice() -> dict:
    return {"username": "alice", "acct": "alice", "token": "t-alice"}


def client(monkeypatch, responses: dict, session=None, saved=None):
    api = Api(responses)

    async def signed_in(request):
        return session or alice()

    async def save_session(request, following):
        (saved if saved is not None else []).append(following)

    monkeypatch.setattr(organization_management, "save_session", save_session)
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

    assert headings(soup) == ["Members", "Managers", "Suborganizations", "Handle", "Hand over", "Delete"]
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


async def test_who_acts_for_the_organization_founds_suborganizations_as_the_organization(monkeypatch):
    soup = await page(monkeypatch, details())
    hint = soup.select(".organization-section:has(.suborganizations) .organization-hint")

    assert soup.select("form[action='/organizations/o1/suborganizations']") == []
    assert [text.get_text() for text in hint] == ["To found one, act as @amce_ and open Organizations."]


async def test_who_only_manages_the_organization_founds_suborganizations_here(monkeypatch):
    soup = await page(monkeypatch, details(["manage"]))

    assert one(soup, "form[action='/organizations/o1/suborganizations'] .organization-hint").get_text() == (
        "The handle continues with the one of this organization: press becomes @press.amce_.")


@pytest.mark.parametrize("to, recipient", [({"user": "erin"}, "@erin"),
                                           ({"organization": "o5", "handle": "beta_"}, "@beta_")])
async def test_an_open_offer_can_be_withdrawn(monkeypatch, to, recipient):
    offer = {"offer": "f1", "to": to, "initiator": "alice"}
    soup = await page(monkeypatch, details(offer=offer))

    assert one(soup, ".organization-offer-open").get_text() == (
        f"Offered to {recipient}. Nothing changes until the offer is accepted.")
    assert soup.select("form[action='/organizations/o1/transfer/withdraw']") != []
    assert soup.select("form[action='/organizations/o1/transfer']") == []


async def test_a_suborganization_is_handed_over_like_any_other(monkeypatch):
    soup = await page(monkeypatch, details(owner={"organization": "o0", "handle": "group_"}))

    assert one(soup, ".organization-owner").get_text().strip() == "Part of @group_"
    form = one(soup, "form[action='/organizations/o1/transfer']")
    assert one(form, "input[name='to']")["placeholder"] == "User name or organization handle"


async def test_handing_over_tells_what_becomes_of_the_handle(monkeypatch):
    text = " ".join((await page(monkeypatch, details())).get_text().split())

    assert "An organization takes it in as a suborganization. Members and managers keep their roles." in text
    assert "it always changes when @amce_ moves into or out of another organization" in text


async def test_deleting_asks_for_confirmation_on_the_page(monkeypatch):
    soup = await page(monkeypatch, details())
    [_, danger] = soup.select("details.organization-danger")

    assert not danger.has_attr("open")
    assert one(danger, "form")["action"] == "/organizations/o1/delete"
    assert "together with all its suborganizations. Nobody can take their handles for a year." in danger.get_text()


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


@pytest.mark.parametrize("entered, recipient", [("erin", "erin"), (" @erin ", "erin"), ("@beta_", "beta_")])
async def test_handing_over_offers_to_a_person_or_an_organization(monkeypatch, entered, recipient):
    app, api = client(monkeypatch, {("POST", "/api/profed/organizations/o1/transfer"): answer(202, {"offer": "f2"})})

    response = await requested(app, "POST", "/organizations/o1/transfer", {"to": entered})

    assert response.headers["location"] == "/organizations/o1/manage?saved=1"
    assert api.calls == [("POST",
                          "/api/profed/organizations/o1/transfer",
                          {"data": {"to": recipient}, "token": "t-alice"})]


@pytest.mark.parametrize("status_code, detail, words", [
    (422, "already_owner", "That is the owner already."),
    (422, "circular", "That organization is part of this one, or an open offer would make it so."),
    (404, "unknown_user", "There is no person with that user name on this instance."),
    (404, "unknown_organization", "There is no organization with that handle on this instance.")])
async def test_an_offer_that_cannot_be_made_is_explained(monkeypatch, status_code, detail, words):
    refused = answer(status_code, {"detail": detail})
    app, api = client(monkeypatch, {**shown(details()), ("POST", "/api/profed/organizations/o1/transfer"): refused})

    response = await requested(app, "POST", "/organizations/o1/transfer", {"to": "alice"})

    assert response.status_code == status_code
    assert one(BeautifulSoup(response.text, "html.parser"), ".inline-error").get_text() == words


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


async def renaming_section(monkeypatch, **changes):
    [section, *_] = (await page(monkeypatch, details(**changes))).select("details.organization-danger")
    return section


def warnings(section) -> str:
    return " ".join(section.get_text().split())


async def test_a_new_handle_is_chosen_after_a_warning(monkeypatch):
    section = await renaming_section(monkeypatch)
    text = warnings(section)

    assert not section.has_attr("open")
    assert one(section, "summary").get_text() == "Change @amce_"
    assert "but only until somebody else takes the old one" in text
    assert "@amce_ is locked for a year, also for this organization. There is no way back before that." in text
    assert "The handles of all suborganizations change with it." in text
    assert "some of them go on showing the old handle" in text


async def test_the_warning_leaves_out_what_does_not_apply(monkeypatch):
    text = warnings(await renaming_section(monkeypatch, name_lock_days=0.0, suborganizations=[]))

    assert "locked" not in text and "suborganizations" not in text


async def test_without_a_lock_the_deletion_promises_none(monkeypatch):
    [_, danger] = (await page(monkeypatch, details(name_lock_days=0.0))).select("details.organization-danger")

    assert "with all its suborganizations." in danger.get_text() and "Nobody can take" not in danger.get_text()


@pytest.mark.parametrize("handle, segment, rest", [("amce_", "amce", "_"), ("press.amce_", "press", ".amce_")])
async def test_only_the_own_part_of_the_handle_can_be_changed(monkeypatch, handle, segment, rest):
    form = one(await renaming_section(monkeypatch, handle=handle, segment=segment), "form")

    assert (form["action"], form["method"]) == ("/organizations/o1/rename", "post")
    assert one(form, "input[name='name']")["value"] == segment
    assert [part.get_text() for part in form.select(".handle-parts > span")] == ["@", rest]
    assert one(form, "input[name='understood']").has_attr("required")


async def test_the_new_handle_is_only_offered_to_the_owner(monkeypatch):
    soup = await page(monkeypatch, details(("manage", "dispose")))

    assert "Handle" not in headings(soup)


@pytest.mark.parametrize("days, words", [(0.0, None),
                                         (1.0, "a day"),
                                         (365.0, "a year"),
                                         (30.0, "30 days"),
                                         (0.5, "0.5 days")])
def test_the_lock_is_told_in_words(days, words):
    assert organization_management.lock_period(days) == words


def renamed(answered: httpx.Response) -> dict:
    return {**shown(details()), ("PUT", "/api/profed/organizations/o1/name"): answered}


def confirmed(name: str = "acme") -> dict:
    return {"name": name, "understood": "yes"}


async def test_a_new_handle_goes_to_the_api(monkeypatch):
    saved = []
    app, api = client(monkeypatch, renamed(answer(202, {"id": "o1", "handle": "acme_"})), saved=saved)

    response = await requested(app, "POST", "/organizations/o1/rename", confirmed(" acme "))

    assert (response.status_code, response.headers["location"]) == (303, "/organizations/o1/manage?renamed=acme_")
    assert api.calls == [("PUT", "/api/profed/organizations/o1/name", {"data": {"name": "acme"}, "token": "t-alice"})]
    assert saved == []


async def test_nothing_happens_without_the_confirmation(monkeypatch):
    app, api = client(monkeypatch, renamed(answer(202, {"id": "o1", "handle": "acme_"})))

    response = await requested(app, "POST", "/organizations/o1/rename", {"name": "acme"})

    assert response.status_code == 422
    assert "Please confirm that you know there is no quick way back." in response.text
    assert BeautifulSoup(response.text, "html.parser").select("details[open] input[name='name'][value='acme']") != []
    assert [method for method, _, _ in api.calls] == ["GET"]


def acting(organization: str) -> dict:
    return {"username": "amce_",
            "acct": "amce_@profed.example",
            "display_name": "amce_",
            "token": "t-amce",
            "acting": organization,
            "checked": time.time()}


async def session_after_renaming(monkeypatch, organization: str, answered: httpx.Response) -> list:
    saved = []
    app, api = client(monkeypatch, renamed(answered), acting(organization), saved)
    with configured({"profed": {"run": ""}, "web_server": {"domain": "profed.example"}}):
        await requested(app, "POST", "/organizations/o1/rename", confirmed())
    return saved


async def test_who_acts_for_the_organization_goes_on_under_the_new_handle(monkeypatch):
    [session] = await session_after_renaming(monkeypatch, "o1", answer(202, {"id": "o1", "handle": "acme_"}))

    assert (session["username"], session["acct"], session["display_name"], session["acting"]) == (
        "acme_", "acme_@profed.example", "acme_", "o1")


async def test_who_acts_for_another_organization_keeps_its_handle(monkeypatch):
    assert await session_after_renaming(monkeypatch, "o2", answer(202, {"id": "o1", "handle": "acme_"})) == []


async def test_a_refused_handle_does_not_reach_the_session(monkeypatch):
    assert await session_after_renaming(monkeypatch, "o1", answer(409, {"detail": "name_taken"})) == []


async def test_the_new_handle_is_announced(monkeypatch):
    soup = await page(monkeypatch, details(), "/organizations/o1/manage?renamed=acme_")

    assert one(soup, ".organizations-notice").get_text() == (
        "The handle is changing to @acme_. The page shows it in a moment.")


@pytest.mark.parametrize("status_code, detail, words", [
    (409, "name_taken", "This handle is taken."),
    (409,
     {"error": "name_locked", "until": "2027-12-23T10:00:00+00:00"},
     "This handle was given up and stays locked until 2027-12-23."),
    (422, "same_name", "That is the handle already."),
    (422, "moderation_organization", "can neither be renamed, handed over nor deleted")])
async def test_a_refused_handle_is_explained(monkeypatch, status_code, detail, words):
    app, api = client(monkeypatch, renamed(answer(status_code, {"detail": detail})))

    response = await requested(app, "POST", "/organizations/o1/rename", confirmed())
    soup = BeautifulSoup(response.text, "html.parser")

    assert response.status_code == status_code
    assert words in one(soup, ".inline-error").get_text()
    assert one(soup, "details[open] form[action='/organizations/o1/rename'] input[name='name']")["value"] == "acme"


async def test_an_explanation_nobody_knows_is_an_error_page(monkeypatch):
    app, api = client(monkeypatch, renamed(answer(422, {"detail": [{"loc": ["body", "name"]}]})))

    response = await requested(app, "POST", "/organizations/o1/rename", confirmed())

    assert "inline-error" not in response.text and response.status_code >= 400

