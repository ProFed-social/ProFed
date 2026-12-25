# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from functools import cache
from urllib.parse import urlencode

import httpx
import pytest
from bs4 import BeautifulSoup
from fastapi import FastAPI

from profed.components.client import auth, errors, organizations, templating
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
        return self.responses.get((method, path), answer(404))


def alice() -> dict:
    return {"username": "alice", "acct": "alice", "display_name": "Alice", "token": "t-alice"}


def for_amce() -> dict:
    return {**alice(), "username": "amce_", "acct": "amce_", "display_name": "AMCE", "token": "t-amce", "acting": "o1"}


def everything() -> list:
    return ["edit", "manage", "rename", "dispose"]


def summary(organization_id: str, handle: str, name: str, roles: list, avatar: str = "", rights=()) -> dict:
    return {"id": organization_id,
            "handle": handle,
            "name": name,
            "avatar": avatar or placeholder_avatar(),
            "roles": roles,
            "rights": list(rights)}


def mine() -> list:
    return [summary("o1", "amce_", "AMCE", ["owner", "manager"], "https://test.local/media/amce.png", everything()),
            summary("o2", "press.amce_", "Press", ["member"], rights=["edit"]),
            summary("o3", "beta_", "Beta", ["manager"], rights=["manage"])]


def acting_listing(suborganizations=(), offers=None, rights=("edit", "manage")) -> dict:
    return {**listing(list(suborganizations), offers),
            ("GET", "/api/profed/organizations/o1"): answer(200, {"id": "o1",
                                                                  "handle": "amce_",
                                                                  "avatar": placeholder_avatar(),
                                                                  "profile": {"name": "AMCE"},
                                                                  "rights": list(rights)})}


def listing(organizations=None, offers=None) -> dict:
    return {("GET", "/api/profed/organizations"): answer(200, mine() if organizations is None else organizations),
            ("GET", "/api/profed/organizations/offers"): answer(200, offers or [])}


def client(monkeypatch, responses: dict, session=None):
    api = Api(responses)

    async def signed_in(request):
        return session or alice()

    monkeypatch.setattr(organizations, "api_client", lambda: api)
    monkeypatch.setattr(organizations, "environment", rendering)
    monkeypatch.setattr(errors, "environment", rendering)
    monkeypatch.setattr(auth, "current_user_optional", signed_in)
    monkeypatch.setattr(auth, "api_client", lambda: Api({}))
    app = FastAPI()
    errors.mount(app)
    app.include_router(organizations.router)
    return app, api


async def requested(app: FastAPI, method: str, path: str, form=None) -> httpx.Response:
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://test.local") as http:
        return await http.request(method,
                                  path,
                                  content=urlencode(form) if form is not None else None,
                                  headers={"content-type": "application/x-www-form-urlencoded"} if form else {})


async def shown(app: FastAPI, path: str = "/organizations") -> BeautifulSoup:
    return BeautifulSoup((await requested(app, "GET", path)).text, "html.parser")


def entries(page: BeautifulSoup, kind: str) -> list:
    return page.select(f".organization-list.{kind} .organization-entry")


async def test_every_organization_shows_its_face_and_my_roles(monkeypatch):
    app, api = client(monkeypatch, listing())

    listed = entries(await shown(app), "mine")

    assert [one(entry, ".identity-name").get_text() for entry in listed] == ["AMCE", "Press", "Beta"]
    assert [one(entry, ".acct").get_text() for entry in listed] == ["@amce_", "@press.amce_", "@beta_"]
    assert [[chip.get_text() for chip in entry.select(".chip")] for entry in listed] == [["owner", "manager"],
                                                                                         ["member"],
                                                                                         ["manager"]]
    assert one(listed[0], "img.avatar")["src"] == "https://test.local/media/amce.png"
    assert one(listed[1], ".avatar-fallback").get_text() == "PR"


async def test_owners_and_members_act_for_their_organization(monkeypatch):
    app, api = client(monkeypatch, listing())

    listed = entries(await shown(app), "mine")

    targets = [[field["value"] for field in entry.select("form[action='/identities'] input[name=identity]")]
               for entry in listed]

    assert targets == [["o1"], ["o2"], []]


async def test_the_organization_acted_for_stands_on_top(monkeypatch):
    app, api = client(monkeypatch, acting_listing(), for_amce())

    [above] = entries(await shown(app), "acting")

    assert (one(above, ".identity-name").get_text(), one(above, ".acct").get_text()) == ("AMCE", "@amce_")
    assert one(above, ".organization-active").get_text() == "Acting as this organization"
    assert above.select("form[action='/identities']") == []
    assert [link["href"] for link in above.select("a.button")] == ["/organizations/o1/edit", "/organizations/o1/manage"]


async def test_acting_for_an_organization_the_page_is_about_its_suborganizations(monkeypatch):
    app, api = client(monkeypatch,
                      acting_listing([summary("o2", "press.amce_", "Press", ["member"], rights=everything()),
                                      summary("o6", "tv.amce_", "TV", [], rights=["manage", "dispose"])]),
                      for_amce())

    page = await shown(app)
    listed = entries(page, "mine")

    assert [one(entry, ".acct").get_text() for entry in listed] == ["@press.amce_", "@tv.amce_"]
    assert [[control.get_text() for control in entry.select(".button")] for entry in listed] == [["Act as",
                                                                                                  "Edit",
                                                                                                  "Manage"],
                                                                                                 ["Manage"]]
    assert [heading.get_text() for heading in page.select("h2")] == ["Suborganizations of @amce_",
                                                                     "Found a suborganization of @amce_"]


async def test_an_organization_without_suborganizations_says_so(monkeypatch):
    app, api = client(monkeypatch, acting_listing(), for_amce())

    assert one(await shown(app), ".organizations-empty").get_text() == "@amce_ has no suborganizations yet."


async def test_a_suborganization_continues_the_handle(monkeypatch):
    app, api = client(monkeypatch, acting_listing(), for_amce())

    form = one(await shown(app), "form[action='/organizations']")

    assert one(form, ".organization-hint").get_text() == (
        "The handle continues with the one of @amce_: press becomes @press.amce_.")
    assert one(form, "button").get_text() == "Found suborganization"


async def test_who_may_not_found_suborganizations_gets_no_form(monkeypatch):
    app, api = client(monkeypatch, acting_listing(rights=["edit"]), for_amce())

    page = await shown(app)

    assert page.select("form[action='/organizations']") == []
    assert one(page, ".organization-hint").get_text() == (
        "Only the owner and the managers of @amce_ found suborganizations.")


async def test_a_refused_suborganization_keeps_the_entries(monkeypatch):
    app, api = client(monkeypatch,
                      {**acting_listing(),
                       ("POST", "/api/profed/organizations"): answer(409, {"detail": "name_taken"})},
                      for_amce())

    response = await requested(app, "POST", "/organizations", {"name": "press", "display_name": "Press"})
    page = BeautifulSoup(response.text, "html.parser")

    assert (response.status_code, one(page, "input[name=name]")["value"]) == (409, "press")
    assert one(page, ".inline-error").get_text() == "This handle is taken."
    assert one(page, ".organization-list.acting .acct").get_text() == "@amce_"


async def test_the_page_of_an_organization_asks_with_its_token(monkeypatch):
    app, api = client(monkeypatch, acting_listing(), for_amce())

    await shown(app)

    assert sorted((path, kwargs["token"]) for method, path, kwargs in api.calls) == [
        ("/api/profed/organizations", "t-amce"),
        ("/api/profed/organizations/o1", "t-amce"),
        ("/api/profed/organizations/offers", "t-amce")]


async def test_the_page_asks_with_the_token_of_the_session(monkeypatch):
    app, api = client(monkeypatch, listing())

    await shown(app)

    asked = [(path, kwargs["token"]) for method, path, kwargs in api.calls]

    assert asked == [("/api/profed/organizations", "t-alice"), ("/api/profed/organizations/offers", "t-alice")]


def offered(handle: str = "gamma_", to=None, organization_id: str = "o4") -> dict:
    return {"organization": {**summary(organization_id, handle, "Gamma", []), "segment": handle[:-1].split(".")[0]},
            "offer": "f1",
            "initiator": "carol",
            "to": to or {"user": "alice"}}


def beta() -> dict:
    return {"organization": "o5", "handle": "beta_"}


async def test_an_offer_can_be_accepted_or_declined(monkeypatch):
    app, api = client(monkeypatch, listing(offers=[offered()]))

    [offer] = entries(await shown(app), "offers")

    assert one(offer, ".identity-name").get_text() == "Gamma"
    assert one(offer, ".organization-offer").get_text() == "offered by @carol"
    assert [form["action"] for form in offer.select("form")] == ["/organizations/o4/transfer/accept",
                                                                 "/organizations/o4/transfer/decline"]
    assert one(offer, "button[form]")["form"] == offer.select("form")[0]["id"] == "accept-o4"


@pytest.mark.parametrize("handle, to, parts, words",
                         [("gamma_", None, ("gamma", "_"), "It keeps its handle unless you change it."),
                          ("lab.gamma_",
                           None,
                           ("lab", "_"),
                           "It becomes an organization of its own. @lab.gamma_ leads to the new handle until"),
                          ("gamma_",
                           beta(),
                           ("gamma", ".beta_"),
                           "It becomes a suborganization of @beta_. @gamma_ leads to the new handle until")])
async def test_an_offer_tells_what_becomes_of_the_handle(monkeypatch, handle, to, parts, words):
    app, api = client(monkeypatch, listing(offers=[offered(handle, to)]))

    [offer] = entries(await shown(app), "offers")

    assert (one(offer, "input[name='name']")["value"], offer.select(".handle-parts > span")[1].get_text()) == parts
    assert one(offer, ".organization-hint").get_text().strip().startswith(words)


async def test_an_offer_to_an_organization_says_which(monkeypatch):
    app, api = client(monkeypatch, listing(offers=[offered(to=beta())]))

    assert one(await shown(app), ".organization-offer").get_text() == "offered by @carol to @beta_"


async def test_without_offers_there_is_no_such_section(monkeypatch):
    app, api = client(monkeypatch, listing())

    assert "Offers" not in [heading.get_text() for heading in (await shown(app)).select("h2")]


async def test_without_roles_the_page_says_so(monkeypatch):
    app, api = client(monkeypatch, listing(organizations=[]))

    empty = one(await shown(app), ".organizations-empty")

    assert empty.get_text() == "You have no role in any organization yet."


def accepting() -> tuple[str, str]:
    return ("POST", "/api/profed/organizations/o4/transfer/accept")


async def test_accepting_an_offer_tells_the_api(monkeypatch):
    app, api = client(monkeypatch, {accepting(): answer(202, {"id": "o4", "handle": "lab.beta_"})})

    response = await requested(app, "POST", "/organizations/o4/transfer/accept", {"name": " lab "})

    assert (response.status_code, response.headers["location"]) == (303, "/organizations?accepted=lab.beta_")
    assert api.calls == [(*accepting(), {"data": {"name": "lab"}, "token": "t-alice"})]


async def test_an_accepted_organization_is_announced(monkeypatch):
    app, api = client(monkeypatch, listing())

    notice = one(await shown(app, "/organizations?accepted=lab.beta_"), ".organizations-notice")

    assert notice.get_text() == "@lab.beta_ is moving over. That takes a moment."


async def test_a_handle_that_is_taken_can_be_changed_and_tried_again(monkeypatch):
    offers = [offered("lab.gamma_"), offered("lab.delta_", organization_id="o6")]
    app, api = client(monkeypatch, {**listing(offers=offers), accepting(): answer(409, {"detail": "name_taken"})})

    response = await requested(app, "POST", "/organizations/o4/transfer/accept", {"name": "lab2"})
    [refused, other] = entries(BeautifulSoup(response.text, "html.parser"), "offers")

    assert response.status_code == 409
    assert one(refused, ".inline-error").get_text() == "This handle is taken."
    assert one(refused, "input[name='name']")["value"] == "lab2"
    assert (other.select(".inline-error"), one(other, "input[name='name']")["value"]) == ([], "lab")


async def test_declining_an_offer_tells_the_api(monkeypatch):
    app, api = client(monkeypatch, {("POST", "/api/profed/organizations/o4/transfer/decline"): answer(202, {})})

    response = await requested(app, "POST", "/organizations/o4/transfer/decline")

    assert response.status_code == 303
    assert api.calls[0][1] == "/api/profed/organizations/o4/transfer/decline"


async def test_an_offer_gone_meanwhile_is_not_found(monkeypatch):
    app, api = client(monkeypatch, {})

    assert (await requested(app, "POST", "/organizations/o4/transfer/accept")).status_code == 404


async def test_founding_hands_name_and_handle_to_the_api(monkeypatch):
    app, api = client(monkeypatch,
                      {("POST", "/api/profed/organizations"): answer(202, {"id": "o9", "handle": "delta_"})})

    response = await requested(app, "POST", "/organizations", {"name": " delta ", "display_name": "Delta "})

    assert (response.status_code, response.headers["location"]) == (303, "/organizations?founded=delta_")
    assert api.calls == [("POST",
                          "/api/profed/organizations",
                          {"data": {"name": "delta", "display_name": "Delta"}, "token": "t-alice"})]


async def test_a_new_organization_is_announced_until_it_shows_up(monkeypatch):
    app, api = client(monkeypatch, listing())

    notice = one(await shown(app, "/organizations?founded=delta_"), ".organizations-notice")

    assert notice.get_text() == "@delta_ is being set up and shows up here in a moment."


async def test_a_listed_organization_needs_no_announcement(monkeypatch):
    app, api = client(monkeypatch, listing())

    assert (await shown(app, "/organizations?founded=beta_")).select(".organizations-notice") == []


async def test_a_taken_handle_keeps_the_entries(monkeypatch):
    app, api = client(monkeypatch,
                      {**listing(), ("POST", "/api/profed/organizations"): answer(409, {"detail": "name_taken"})})

    response = await requested(app, "POST", "/organizations", {"name": "amce", "display_name": "Another AMCE"})
    page = BeautifulSoup(response.text, "html.parser")

    assert response.status_code == 409
    assert one(page, ".organization-found .inline-error").get_text() == "This handle is taken."
    assert [field["value"] for field in page.select(".organization-found input")] == ["Another AMCE", "amce"]


async def test_an_invalid_handle_is_explained(monkeypatch):
    app, api = client(monkeypatch,
                      {**listing(), ("POST", "/api/profed/organizations"): answer(422, {"detail": "invalid_name"})})

    response = await requested(app, "POST", "/organizations", {"name": "-x", "display_name": "X"})

    assert response.status_code == 422
    assert "starts and ends with a letter or digit" in response.text


async def test_a_failing_api_is_an_error_page(monkeypatch):
    app, api = client(monkeypatch, {**listing(), ("POST", "/api/profed/organizations"): answer(500, {})})

    response = await requested(app, "POST", "/organizations", {"name": "delta", "display_name": "Delta"})

    assert (response.status_code, "Something went wrong" in response.text) == (500, True)


async def test_owners_and_members_edit_owners_and_managers_manage(monkeypatch):
    app, api = client(monkeypatch, listing())

    listed = entries(await shown(app), "mine")
    links = [[link["href"] for link in entry.select("a.button")] for entry in listed]

    assert links == [["/organizations/o1/edit", "/organizations/o1/manage"],
                     ["/organizations/o2/edit"],
                     ["/organizations/o3/manage"]]


async def test_a_deleted_organization_is_announced(monkeypatch):
    app, api = client(monkeypatch, listing())

    notice = one(await shown(app, "/organizations?deleted=beta_"), ".organizations-notice")

    assert notice.get_text() == "@beta_ is being deleted and disappears from here in a moment."


async def test_a_locked_handle_says_until_when(monkeypatch):
    locked = answer(409, {"detail": {"error": "name_locked", "until": "2027-06-01T08:30:00+00:00"}})
    app, api = client(monkeypatch, {**listing(), ("POST", "/api/profed/organizations"): locked})

    response = await requested(app, "POST", "/organizations", {"name": "acme", "display_name": "ACME"})
    page = BeautifulSoup(response.text, "html.parser")

    assert response.status_code == 409
    assert one(page, ".organization-found .inline-error").get_text() == (
        "This handle was given up and stays locked until 2027-06-01.")

