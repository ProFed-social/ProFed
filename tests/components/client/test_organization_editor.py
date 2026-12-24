# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from functools import cache
from urllib.parse import urlencode

import httpx
import pytest
from bs4 import BeautifulSoup
from fastapi import FastAPI
from starlette.datastructures import FormData

from profed.components.client import auth, errors, organization_editor, templating
from profed.models.mastodon import placeholder_avatar


@cache
def rendering():
    return templating.build_environment(templating.standard_templates(), None)


def one(node, selector: str):
    [found] = node.select(selector)
    return found


def answer(status_code: int, payload=None) -> httpx.Response:
    return httpx.Response(status_code, json=payload, request=httpx.Request("GET", "https://test.local/api"))


def tree() -> list[dict]:
    def node(code: str, title: str, *children: dict) -> dict:
        return {"code": code, "title": title, "children": list(children)}

    return [node("A", "Agriculture", node("01", "Crop", node("014", "Animal production"))),
            node("K", "Information",
                 node("62", "Computing",
                      node("621", "Programming", node("6211", "Games"), node("6219", "Other programming"))))]


def countries() -> list[dict]:
    return [{"code": "DE", "name": "Germany"}, {"code": "CH", "name": "Switzerland"}]


def languages() -> list[dict]:
    return [{"code": "ab", "name": "Abkhazian"},
            {"code": "en", "name": "English"},
            {"code": "fr", "name": "French"},
            {"code": "de", "name": "German"}]


def profile(**changes) -> dict:
    return {"name": "AMCE",
            "summary": "<p>We <strong>build</strong></p>",
            "note": "We **build**",
            "slogan": "Things that work",
            "fields": [{"name": "Web", "value": "https://amce.example"}],
            "industry": "6219",
            "size": "11-50",
            "kind": "privately_held",
            "founded": 1999,
            "specialities": ["Rockets", "Anvils"],
            "locations": [{"name": "Head office",
                           "street": "Main 1",
                           "postal_code": "8050",
                           "locality": "Zurich",
                           "region": None,
                           "country": "CH",
                           "headquarters": True}],
            "languages": ["en", "de"],
            **changes}


def details(rights=("edit",), **changes) -> dict:
    return {"id": "o1",
            "handle": "amce_",
            "owner": {"user": "alice"},
            "avatar": placeholder_avatar(),
            "profile": profile(**changes),
            "my_roles": ["member"],
            "rights": list(rights)}


class Api:
    def __init__(self, responses: dict):
        self.responses = responses
        self.calls = []

    async def get(self, path, **kwargs):
        return self.matched("GET", path, kwargs)

    async def patch(self, path, **kwargs):
        return self.matched("PATCH", path, kwargs)

    def matched(self, method: str, path: str, kwargs: dict) -> httpx.Response:
        self.calls.append((method, path, kwargs))
        return self.responses.get((method, path), answer(404))


def standard(responses=None) -> dict:
    return {("GET", "/api/profed/organizations/o1"): answer(200, details()),
            ("GET", "/api/profed/industries"): answer(200, tree()),
            ("GET", "/api/profed/countries"): answer(200, countries()),
            ("GET", "/api/profed/languages"): answer(200, languages()),
            **(responses or {})}


def acting(organization: str = "o1") -> dict:
    return {"username": "amce_", "acct": "amce_", "token": "t-amce", "acting": organization}


def client(monkeypatch, responses: dict, session=None, saved=None):
    api = Api(responses)

    async def signed_in(request):
        return session or acting()

    async def save_session(request, following):
        (saved if saved is not None else []).append(following)

    monkeypatch.setattr(organization_editor, "save_session", save_session)
    monkeypatch.setattr(organization_editor, "api_client", lambda: api)
    monkeypatch.setattr(organization_editor, "environment", rendering)
    monkeypatch.setattr(errors, "environment", rendering)
    monkeypatch.setattr(auth, "current_user_optional", signed_in)
    monkeypatch.setattr(auth, "api_client", lambda: Api({}))
    app = FastAPI()
    errors.mount(app)
    app.include_router(organization_editor.router)
    return app, api


async def requested(app: FastAPI, method: str, path: str, form=None) -> httpx.Response:
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://test.local") as http:
        return await http.request(method,
                                  path,
                                  content=urlencode(form) if form is not None else None,
                                  headers={"content-type": "application/x-www-form-urlencoded"} if form else {})


async def editor(monkeypatch, responses=None) -> BeautifulSoup:
    app, api = client(monkeypatch, standard(responses))
    return BeautifulSoup((await requested(app, "GET", "/organizations/o1/edit")).text, "html.parser")


def value(page: BeautifulSoup, name: str) -> str:
    field = one(page, f"[name='{name}']")
    return field.get_text() if field.name == "textarea" else str(field["value"])


def chosen(page: BeautifulSoup, name: str) -> str:
    return str(one(page, f"select[name='{name}'] option[selected]")["value"])


async def test_the_editor_shows_the_profile(monkeypatch):
    page = await editor(monkeypatch)

    assert [value(page, name) for name in ("display_name", "slogan", "note", "founded")] == [
        "AMCE", "Things that work", "We **build**", "1999"]
    assert value(page, "specialities") == "Rockets\nAnvils"
    assert (chosen(page, "size"), chosen(page, "kind")) == ("11-50", "privately_held")
    assert [field["value"] for field in page.select("#editor-field input")] == ["Web", "https://amce.example"]


async def test_the_editor_posts_to_the_organization(monkeypatch):
    form = one(await editor(monkeypatch), "form#organization-editor")

    assert form["hx-post"] == "/organizations/o1/edit"


async def test_a_location_shows_its_address_and_the_headquarters(monkeypatch):
    page = await editor(monkeypatch)
    [location] = page.select("#editor-location .editor-entry")

    assert [field["value"] for field in location.select("input[type=text]")] == ["Head office",
                                                                                 "Main 1",
                                                                                 "8050",
                                                                                 "Zurich",
                                                                                 ""]
    assert one(location, "input[name=headquarters]").has_attr("checked")


def countries_offered(location) -> list[tuple[str, str]]:
    return [(str(option["value"]), option.get_text()) for option in location.select("select[name$='[country]'] option")]


async def test_the_country_is_chosen_from_the_list_by_name(monkeypatch):
    [location] = (await editor(monkeypatch)).select("#editor-location .editor-entry")

    assert countries_offered(location) == [("", "—"), ("DE", "Germany"), ("CH", "Switzerland")]
    assert str(one(location, "select[name$='[country]'] option[selected]")["value"]) == "CH"


async def test_a_country_written_before_the_list_stays_selected(monkeypatch):
    legacy = [{"name": "Lab", "country": "Schweiz", "headquarters": False}]
    page = await editor(monkeypatch, {("GET", "/api/profed/organizations/o1"): answer(200, details(locations=legacy))})
    [location] = page.select("#editor-location .editor-entry")

    assert countries_offered(location)[:2] == [("", "—"), ("Schweiz", "Schweiz")]
    assert str(one(location, "select[name$='[country]'] option[selected]")["value"]) == "Schweiz"


def languages_offered(page) -> list[tuple[str, bool]]:
    return [(str(box["value"]), box.has_attr("checked"))
            for box in page.select("#language-choices input[name=languages]")]


async def test_the_languages_are_chosen_from_the_list_with_the_chosen_first(monkeypatch):
    page = await editor(monkeypatch)

    assert languages_offered(page) == [("en", True), ("de", True), ("ab", False), ("fr", False)]
    assert one(page, "label.listed-choice[data-choice='german de']").get_text(" ", strip=True) == "German de"


async def test_the_languages_can_be_filtered(monkeypatch):
    page = await editor(monkeypatch)

    assert one(page, "[data-choice-filter]")["data-choice-filter"] == "language-choices"
    assert one(page, "script[src='/static/choice_filter.js']").has_attr("defer")


async def test_the_industry_of_the_organization_is_chosen_with_its_path_open(monkeypatch):
    page = await editor(monkeypatch)

    assert [radio["value"] for radio in page.select("input[name=industry][checked]")] == ["6219"]
    opened = [one(node, ":scope > summary input")["value"] for node in page.select("details[open]")]

    assert opened == ["K", "62", "621"]


async def test_a_chosen_group_shows_its_classes_closed(monkeypatch):
    page = await editor(monkeypatch, {("GET", "/api/profed/organizations/o1"): answer(200, details(industry="621"))})
    opened = [one(node, ":scope > summary input")["value"] for node in page.select("details[open]")]

    assert opened == ["K", "62"]


async def test_every_level_of_the_industries_can_be_chosen(monkeypatch):
    page = await editor(monkeypatch)

    assert [radio["value"] for radio in page.select("input[name=industry]")] == [
        "", "A", "01", "014", "K", "62", "621", "6211", "6219"]


async def test_without_an_industry_nothing_is_open(monkeypatch):
    page = await editor(monkeypatch, {("GET", "/api/profed/organizations/o1"): answer(200, details(industry=None))})

    assert [radio["value"] for radio in page.select("input[name=industry][checked]")] == [""]
    assert page.select("details[open]") == []


async def test_the_tree_can_be_filtered(monkeypatch):
    page = await editor(monkeypatch)

    assert one(page, "[data-industry-filter]")["data-industry-filter"] == "industry-tree"
    assert one(page, "li.industry-node[data-industry^='6219']")["data-industry"] == "6219 other programming"
    assert one(page, "script[src='/static/industry_filter.js']").has_attr("defer")


async def test_only_the_owner_and_the_members_edit(monkeypatch):
    app, api = client(monkeypatch,
                      standard({("GET", "/api/profed/organizations/o1"): answer(200, details(("manage",)))}))

    response = await requested(app, "GET", "/organizations/o1/edit")

    assert response.status_code == 403
    assert "You cannot edit this organization" in response.text


async def test_an_unknown_organization_is_not_found(monkeypatch):
    app, api = client(monkeypatch, standard({("GET", "/api/profed/organizations/o1"): answer(404)}))

    assert (await requested(app, "GET", "/organizations/o9/edit")).status_code == 404


def submitted() -> dict:
    return {"display_name": "AMCE Group",
            "slogan": "",
            "note": "We **build**\r\nmore",
            "industry": "621",
            "size": "51-200",
            "kind": "",
            "founded": "2001",
            "specialities": "Rockets\r\n\r\nAnvils",
            "languages": "en",
            "field[a1][name]": "Web",
            "field[a1][value]": "https://amce.example",
            "field[b2][name]": "",
            "field[b2][value]": "",
            "location[c3][token]": "c3",
            "location[c3][name]": "Lab",
            "location[c3][locality]": "Basel",
            "location[d4][token]": "d4",
            "location[d4][name]": "Head office",
            "location[d4][country]": "CH",
            "location[e5][token]": "e5",
            "headquarters": "d4",
            "credit_members": "on"}


async def test_saving_sends_the_whole_profile(monkeypatch):
    app, api = client(monkeypatch,
                      standard({("PATCH", "/api/profed/organizations/o1"): answer(200, details(name="AMCE Group"))}))

    await requested(app, "POST", "/organizations/o1/edit", submitted())
    [(method, path, kwargs)] = [call for call in api.calls if call[0] == "PATCH"]

    assert kwargs["token"] == "t-amce"
    assert kwargs["data"] == {"display_name": "AMCE Group",
                              "note": "We **build**\nmore",
                              "slogan": "",
                              "industry": "621",
                              "size": "51-200",
                              "kind": "",
                              "founded": "2001",
                              "specialities": "Rockets\n\nAnvils",
                              "languages": "en",
                              "fields_attributes[0][name]": "Web",
                              "fields_attributes[0][value]": "https://amce.example",
                              "fields_attributes[1][name]": "",
                              "fields_attributes[1][value]": "",
                              **{f"locations[0][{key}]": value
                                 for key, value in (("name", "Lab"),
                                                    ("street", ""),
                                                    ("postal_code", ""),
                                                    ("locality", "Basel"),
                                                    ("region", ""),
                                                    ("country", ""),
                                                    ("headquarters", "false"))},
                              **{f"locations[1][{key}]": value
                                 for key, value in (("name", "Head office"),
                                                    ("street", ""),
                                                    ("postal_code", ""),
                                                    ("locality", ""),
                                                    ("region", ""),
                                                    ("country", "CH"),
                                                    ("headquarters", "true"))},
                              **{f"locations[2][{key}]": "" for key in organization_editor.address_keys()},
                              "locations[2][headquarters]": "false",
                              "credit_members": "true"}


async def test_an_unticked_switch_stops_crediting_the_members(monkeypatch):
    app, api = client(monkeypatch,
                      standard({("PATCH", "/api/profed/organizations/o1"): answer(200, details(credit_members=False))}))

    unticked = [item for item in submitted().items() if item[0] != "credit_members"]
    await requested(app, "POST", "/organizations/o1/edit", unticked)
    [(method, path, kwargs)] = [call for call in api.calls if call[0] == "PATCH"]

    assert kwargs["data"]["credit_members"] == "false"


async def test_the_members_are_credited_unless_switched_off(monkeypatch):
    switch = one(await editor(monkeypatch), "input[name='credit_members']")

    assert (switch["type"], switch.has_attr("checked")) == ("checkbox", True)


async def test_a_switched_off_organization_shows_the_switch_off(monkeypatch):
    page = await editor(monkeypatch,
                        {("GET", "/api/profed/organizations/o1"): answer(200, details(credit_members=False))})

    assert not one(page, "input[name='credit_members']").has_attr("checked")


async def test_the_switch_says_who_sees_the_member(monkeypatch):
    section = one(await editor(monkeypatch), "fieldset:has(input[name='credit_members'])")

    assert one(section, "legend").get_text() == "Posts"
    assert "Only ProFed servers" in section.get_text()


async def sent_languages(monkeypatch, form) -> str:
    app, api = client(monkeypatch,
                      standard({("PATCH", "/api/profed/organizations/o1"): answer(200, details(name="AMCE Group"))}))

    await requested(app, "POST", "/organizations/o1/edit", form)
    [(method, path, kwargs)] = [call for call in api.calls if call[0] == "PATCH"]
    return kwargs["data"]["languages"]


async def test_every_chosen_language_is_sent(monkeypatch):
    assert await sent_languages(monkeypatch, [*submitted().items(), ("languages", "fr")]) == "en,fr"


async def test_choosing_no_language_clears_them(monkeypatch):
    assert await sent_languages(monkeypatch, [item for item in submitted().items() if item[0] != "languages"]) == ""


async def test_a_saved_profile_shows_what_the_server_kept(monkeypatch):
    app, api = client(monkeypatch,
                      standard({("PATCH", "/api/profed/organizations/o1"): answer(200, details(name="AMCE Group"))}))

    response = await requested(app, "POST", "/organizations/o1/edit", submitted())
    form = BeautifulSoup(response.text, "html.parser")

    assert one(form, ".form-status.saved").get_text() == "Profile saved."
    assert value(form, "display_name") == "AMCE Group"
    assert one(form, "form")["hx-post"] == "/organizations/o1/edit"


async def test_an_unreadable_entry_keeps_what_was_typed(monkeypatch):
    app, api = client(monkeypatch,
                      standard({("PATCH", "/api/profed/organizations/o1"): answer(422, {"detail": "invalid_profile"})}))

    response = await requested(app, "POST", "/organizations/o1/edit", submitted())
    form = BeautifulSoup(response.text, "html.parser")

    assert response.status_code == 422
    assert "could not be read" in one(form, ".form-status.error").get_text()
    assert (value(form, "display_name"), [code for code, checked in languages_offered(form) if checked]) == (
        "AMCE Group", ["en"])
    locations = form.select("#editor-location .editor-entry")

    assert [one(location, "input[name$='[name]']")["value"] for location in locations] == ["Lab", "Head office"]
    assert [one(location, "input[name=headquarters]").has_attr("checked") for location in locations] == [False, True]


async def test_a_lost_membership_says_so(monkeypatch):
    app, api = client(monkeypatch,
                      standard({("PATCH", "/api/profed/organizations/o1"): answer(403, {"detail": "not_permitted"})}))

    response = await requested(app, "POST", "/organizations/o1/edit", submitted())

    assert response.status_code == 403
    assert "You can no longer edit this organization." in response.text


async def test_a_new_location_comes_with_its_own_token(monkeypatch):
    app, api = client(monkeypatch, standard())

    first, second = [BeautifulSoup((await requested(app, "GET", "/organizations/editor/entry/location")).text,
                                   "html.parser")
                     for attempt in range(2)]

    assert one(first, "input[name=headquarters]")["value"] != one(second, "input[name=headquarters]")["value"]
    assert one(first, "input[type=hidden]")["value"] == one(first, "input[name=headquarters]")["value"]
    assert countries_offered(first)[1:] == [("DE", "Germany"), ("CH", "Switzerland")]


async def test_a_new_field_needs_no_countries(monkeypatch):
    app, api = client(monkeypatch, {})

    assert (await requested(app, "GET", "/organizations/editor/entry/field")).status_code == 200


async def test_a_new_field_has_label_and_content(monkeypatch):
    app, api = client(monkeypatch, {})

    entry = BeautifulSoup((await requested(app, "GET", "/organizations/editor/entry/field")).text, "html.parser")

    assert len(entry.select("input[name$='[name]'], input[name$='[value]']")) == 2


async def test_an_unknown_entry_is_not_found(monkeypatch):
    app, api = client(monkeypatch, {})

    assert (await requested(app, "GET", "/organizations/editor/entry/skill")).status_code == 404


def test_the_path_leads_down_to_the_code():
    assert organization_editor.path_in(tree(), "6211") == ["K", "62", "621", "6211"]


def test_an_unknown_code_has_no_path():
    assert organization_editor.path_in(tree(), "9999") == []


def test_the_form_reads_back_what_the_editor_shows():
    values = organization_editor.editable_of(profile())
    shown = organization_editor.shown(values)
    form = FormData([*[(name, shown[name]) for name in organization_editor.texts()],
                     *[(f"field[{field['token']}][{key}]", field[key])
                       for field in shown["fields"]
                       for key in ("name", "value")],
                     *[(f"location[{location['token']}][{key}]", location[key])
                       for location in shown["locations"]
                       for key in ("token", *organization_editor.address_keys())],
                     *[("languages", code) for code in shown["languages"]],
                     ("headquarters", shown["locations"][0]["token"]),
                     ("credit_members", "on")])

    assert organization_editor.editable_from(form) == values


def test_an_organization_switched_off_reads_back_switched_off():
    values = organization_editor.editable_of(profile(credit_members=False))

    assert values["credit_members"] is False
    assert organization_editor.editable_from(FormData([]))["credit_members"] is False


def kept(**pictures) -> httpx.Response:
    return answer(200, {"id": "o1", "handle": "amce_", "profile": profile(**pictures)})


async def with_file(app: FastAPI, **fields) -> httpx.Response:
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://test.local") as http:
        return await http.post("/organizations/o1/edit",
                               data=fields,
                               files={"header": ("banner.png", b"data", "image/png")})


async def test_the_editor_shows_the_pictures_of_the_organization(monkeypatch):
    known = answer(200, details(avatar="https://example.com/m1"))
    page = await editor(monkeypatch, {("GET", "/api/profed/organizations/o1"): known})

    assert [one(page, f"[data-picture-choice={kind}]")["data-stored"] for kind in ("avatar", "header")] == [
        "https://example.com/m1", ""]
    assert one(page, "#organization-edit-who img")["src"] == "https://example.com/m1"
    assert page.select('script[src="/static/picture_crop.js"]') != []
    assert page.select("form [data-crop-dialog]") == []


async def test_a_picture_of_the_organization_goes_to_the_server(monkeypatch):
    app, api = client(monkeypatch,
                      standard({("PATCH", "/api/profed/organizations/o1"): kept(header="https://example.com/m2")}))

    page = BeautifulSoup((await with_file(app, display_name="AMCE", profed_header_crop="0,0,9")).text, "html.parser")
    [request] = [kwargs for method, _, kwargs in api.calls if method == "PATCH"]

    assert request["files"] == {"header": ("banner.png", b"data", "image/png")}
    assert (request["data"]["profed_header_crop"], request["data"]["display_name"]) == ("0,0,9", "AMCE")
    assert one(page, "[data-picture-choice=header]")["data-stored"] == "https://example.com/m2"


@pytest.mark.parametrize("session, changed, ids", [
    (acting(), ["https://example.com/m1"], ["organization-edit-who", "identity-button", "identity-current"]),
    (acting("o2"), [], ["organization-edit-who"]),
    ({"username": "alice", "acct": "alice", "token": "t"}, [], ["organization-edit-who"])],
    ids=("acting", "acting for another", "person"))
async def test_the_menu_follows_only_when_acting_for_this_organization(monkeypatch, session, changed, ids):
    saved = []
    app, api = client(monkeypatch,
                      standard({("PATCH", "/api/profed/organizations/o1"): kept(avatar="https://example.com/m1")}),
                      session,
                      saved)

    page = BeautifulSoup((await with_file(app)).text, "html.parser")

    assert [following["avatar"] for following in saved] == changed
    assert [element["id"] for element in page.select("[hx-swap-oob]")] == ids
    assert all(one(element, "img")["src"] == "https://example.com/m1" for element in page.select("[hx-swap-oob]"))


async def test_a_nameless_organization_is_shown_by_its_handle_in_the_menu(monkeypatch):
    saved = []
    app, api = client(monkeypatch, standard({("PATCH", "/api/profed/organizations/o1"): kept(name=None)}), saved=saved)

    await with_file(app)

    assert saved[0]["display_name"] == "amce_"


async def test_a_refused_picture_of_the_organization_stays_in_the_page(monkeypatch):
    app, api = client(monkeypatch,
                      standard({("PATCH", "/api/profed/organizations/o1"): answer(422, {"detail": "file_too_large"})}))

    page = BeautifulSoup((await with_file(app)).text, "html.parser")

    assert "too large" in one(page, ".editor-actions .error").get_text()
    assert one(page, "#editor-pictures")["hx-preserve"] == "true"
    assert page.select("[hx-swap-oob]") == []

