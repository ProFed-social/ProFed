# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import json
import re
from urllib.parse import urlencode

import httpx
from bs4 import BeautifulSoup
from fastapi import FastAPI

from profed.components.client import auth, profile_editor, templating


def answer(status_code, **kwargs):
    return httpx.Response(status_code, request=httpx.Request("GET", "https://test.local/api"), **kwargs)


class Api:
    def __init__(self, responses):
        self.responses = responses
        self.calls = []

    async def get(self, path, **kwargs):
        return self.matched("GET", path, kwargs)

    async def patch(self, path, **kwargs):
        return self.matched("PATCH", path, kwargs)

    def matched(self, method, path, kwargs):
        self.calls.append((method, path, kwargs))
        return next((response for marker, response in self.responses.items() if marker in path), answer(404))


def signed_in(session):
    async def user(request):
        return session
    return user


def editor(monkeypatch, responses, session):
    api = Api(responses)
    saved = []

    async def save(request, value):
        saved.append(value)
    monkeypatch.setattr(profile_editor, "api_client", lambda: api)
    monkeypatch.setattr(auth, "api_client", lambda: api)
    monkeypatch.setattr(profile_editor, "save_session", save)
    monkeypatch.setattr(profile_editor,
                        "environment",
                        lambda: templating.build_environment(templating.standard_templates(), None))
    monkeypatch.setattr(auth, "current_user_optional", signed_in(session))
    app = FastAPI()
    app.include_router(profile_editor.router)
    return app, api, saved


async def fetched(app, method, path, form=None):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://test.local") as client:
        return await client.request(method,
                                    path,
                                    content=urlencode(form) if form is not None else None,
                                    headers={"content-type": "application/x-www-form-urlencoded"} if form else {})


def member():
    return {"username": "alice", "acct": "alice", "token": "tok"}


def pending():
    return {"token": "tok", "profile_pending": True, "posting": {"visibility": "public", "language": ""}}


def references():
    return [{"author": {"name": "Bob"}, "content": {"en": "<p>Great</p>"}}]


def account(**changes):
    return {"id": "1",
            "username": "alice",
            "acct": "alice",
            "display_name": "Alice Example",
            "locked": True,
            "bot": False,
            "discoverable": None,
            "source": {"privacy": "unlisted",
                       "language": "de",
                       "note": "Builds **bridges**.",
                       "fields": [{"name": "Website", "value": "https://alice.example"}],
                       "profed_resume": {"experience": [{"name": "Engineer",
                                                         "organization": "Bridges Inc",
                                                         "start": "2020-01",
                                                         "description": "Designs *spans*.",
                                                         "technologies": ["Steel", "Concrete"],
                                                         "projects": ["Golden Gate", "Øresund"],
                                                         "x-colour": "red"}],
                                         "education": [{"name": "Civil engineering", "organization": "ETH"}],
                                         "skills": [{"name": "Welding"}, {"name": "Statics"}],
                                         "references": references()}},
            **changes}


def page(response):
    return BeautifulSoup(response.text, "html.parser")


def value(soup, pattern):
    return [str(element.get("value", "")) if element.name == "input" else element.get_text()
            for element in soup.find_all(attrs={"name": re.compile(pattern)})]


def sent(api):
    return next(kwargs["data"] for method, path, kwargs in api.calls if method == "PATCH")


def entry_form(section, token, **values):
    return [(f"{section}[{token}][{key}]", text) for key, text in values.items()]


def form(*parts, **plain):
    return [*plain.items(), *(pair for part in parts for pair in part)]


async def test_the_editor_needs_a_login(monkeypatch):
    app, api, saved = editor(monkeypatch, {}, None)

    response = await fetched(app, "GET", "/profile/edit")

    assert (response.status_code, response.headers["location"]) == (303, "/login?next=%2Fprofile%2Fedit")


async def test_the_editor_shows_the_editable_profile(monkeypatch):
    app, api, saved = editor(monkeypatch, {"verify_credentials": answer(200, json=account())}, member())

    soup = page(await fetched(app, "GET", "/profile/edit"))

    assert value(soup, r"^display_name$") == ["Alice Example"]
    assert value(soup, r"^note$") == ["Builds **bridges**."]
    assert value(soup, r"^field\[\w+\]\[name\]$") == ["Website"]
    assert value(soup, r"^field\[\w+\]\[value\]$") == ["https://alice.example"]
    assert value(soup, r"^experience\[\w+\]\[name\]$") == ["Engineer"]
    assert value(soup, r"^experience\[\w+\]\[organization\]$") == ["Bridges Inc"]
    assert value(soup, r"^experience\[\w+\]\[start\]$") == ["2020-01"]
    assert value(soup, r"^experience\[\w+\]\[description\]$") == ["Designs *spans*."]
    assert value(soup, r"^experience\[\w+\]\[technologies\]$") == ["Steel, Concrete"]
    assert value(soup, r"^experience\[\w+\]\[projects\]$") == ["Golden Gate\nØresund"]
    assert json.loads(value(soup, r"^experience\[\w+\]\[kept\]$")[0]) == {"x-colour": "red"}
    assert value(soup, r"^education\[\w+\]\[name\]$") == ["Civil engineering"]
    assert value(soup, r"^education\[\w+\]\[projects\]$") == []
    assert value(soup, r"^skills$") == ["Welding\nStatics"]
    assert json.loads(value(soup, r"^references$")[0]) == references()
    assert api.calls[0][2]["token"] == "tok"


async def test_the_switches_show_their_state_and_remember_it(monkeypatch):
    app, api, saved = editor(monkeypatch, {"verify_credentials": answer(200, json=account())}, member())

    soup = page(await fetched(app, "GET", "/profile/edit"))

    assert [soup.select(f'input[name="{switch}"]')[0].has_attr("checked")
            for switch in ("locked", "bot", "discoverable")] == [True, False, False]
    assert value(soup, r"^shown_") == ["true", "false", "false"]
    assert "not act on" in soup.select("fieldset.editor-switches")[0].get_text()


async def test_every_entry_of_a_section_gets_its_own_token(monkeypatch):
    two = account()
    two["source"]["profed_resume"]["experience"].append({"name": "Apprentice"})
    app, api, saved = editor(monkeypatch, {"verify_credentials": answer(200, json=two)}, member())

    soup = page(await fetched(app, "GET", "/profile/edit"))

    assert len({str(element["name"]) for element in soup.select('input[name^="experience["][name$="][name]"]')}) == 2


async def test_a_new_user_gets_an_empty_editor_to_create_the_profile(monkeypatch):
    app, api, saved = editor(monkeypatch, {"verify_credentials": answer(404, json={"error": "account_not_found"})},
                             pending())

    response = await fetched(app, "GET", "/profile/edit")
    soup = page(response)

    assert response.status_code == 200
    assert "Create your profile" in soup.select("h1")[0].get_text()
    assert value(soup, r"^display_name$") == [""]
    assert value(soup, r"^experience\[") == []
    assert saved == []


async def test_an_existing_user_sees_the_edit_heading(monkeypatch):
    app, api, saved = editor(monkeypatch, {"verify_credentials": answer(200, json=account())}, member())

    soup = page(await fetched(app, "GET", "/profile/edit"))

    assert "Edit profile" in soup.select("h1")[0].get_text()
    assert soup.select('a[href="/@alice"]') != []


async def test_a_pending_session_whose_account_appeared_is_settled(monkeypatch):
    app, api, saved = editor(monkeypatch, {"verify_credentials": answer(200, json=account())}, pending())

    soup = page(await fetched(app, "GET", "/profile/edit"))

    assert saved == [{"token": "tok",
                      "username": "alice",
                      "acct": "alice",
                      "posting": {"visibility": "unlisted", "language": "de"}}]
    assert "Edit profile" in soup.select("h1")[0].get_text()


async def test_saving_sends_the_whole_profile_in_one_request(monkeypatch):
    app, api, saved = editor(monkeypatch, {"update_credentials": answer(200, json=account())}, member())

    await fetched(app, "POST", "/profile/edit", form(entry_form("field", "b2", name="Blog", value="https://b.example"),
                                                     entry_form("field", "a1", name=" Web ", value="https://a.example"),
                                                     display_name=" Alice ",
                                                     note="Hello *you*",
                                                     skills="Welding\n\n Statics \n",
                                                     references='[{"author": {"name": "Bob"}}]'))

    payload = sent(api)
    assert payload["display_name"] == "Alice"
    assert payload["note"] == "Hello *you*"
    assert {key: text for key, text in payload.items() if key.startswith("fields_attributes")} == {
        "fields_attributes[0][name]": "Blog",
        "fields_attributes[0][value]": "https://b.example",
        "fields_attributes[1][name]": "Web",
        "fields_attributes[1][value]": "https://a.example",
        "fields_attributes[2][name]": "",
        "fields_attributes[2][value]": ""}
    assert json.loads(payload["profed_resume"]) == {"experience": [],
                                                    "education": [],
                                                    "projects": [],
                                                    "skills": [{"name": "Welding"}, {"name": "Statics"}],
                                                    "references": [{"author": {"name": "Bob"}}]}


async def test_removing_every_field_still_tells_the_server(monkeypatch):
    app, api, saved = editor(monkeypatch, {"update_credentials": answer(200, json=account())}, member())

    await fetched(app, "POST", "/profile/edit", form(display_name="Alice"))

    assert {key: text for key, text in sent(api).items() if key.startswith("fields_attributes")} == {
        "fields_attributes[0][name]": "",
        "fields_attributes[0][value]": ""}


async def test_resume_entries_keep_the_order_of_the_form(monkeypatch):
    app, api, saved = editor(monkeypatch, {"update_credentials": answer(200, json=account())}, member())

    await fetched(app, "POST", "/profile/edit", form(entry_form("experience", "ff", name="Later", start="2021"),
                                                     entry_form("experience", "0a",
                                                                name=" Engineer ",
                                                                organization="Bridges Inc",
                                                                end="2020-12",
                                                                url="https://bridges.example",
                                                                description="Designs *spans*.",
                                                                technologies="Steel, , Concrete ",
                                                                projects="Golden Gate\n\nØresund",
                                                                kept='{"x-colour": "red", "name": "ignored"}'),
                                                     entry_form("education", "e1", name="Civil", projects="Nope"),
                                                     entry_form("projects", "p1", name="Bridge", technologies="Steel"),
                                                     display_name="Alice"))

    resume = json.loads(sent(api)["profed_resume"])
    assert resume["experience"] == [{"name": "Later", "start": "2021"},
                                    {"x-colour": "red",
                                     "name": "Engineer",
                                     "organization": "Bridges Inc",
                                     "end": "2020-12",
                                     "url": "https://bridges.example",
                                     "description": "Designs *spans*.",
                                     "technologies": ["Steel", "Concrete"],
                                     "projects": ["Golden Gate", "Øresund"]}]
    assert resume["education"] == [{"name": "Civil"}]
    assert resume["projects"] == [{"name": "Bridge", "technologies": ["Steel"]}]


async def test_the_line_breaks_of_the_browser_become_plain(monkeypatch):
    app, api, saved = editor(monkeypatch, {"update_credentials": answer(200, json=account())}, member())

    await fetched(app, "POST", "/profile/edit", form(entry_form("experience", "aa",
                                                                description="One\r\nTwo",
                                                                projects="A\r\nB"),
                                                     display_name="Alice",
                                                     note="Hello\r\n\r\nWorld",
                                                     skills="Welding\r\nStatics"))

    resume = json.loads(sent(api)["profed_resume"])
    assert sent(api)["note"] == "Hello\n\nWorld"
    assert resume["experience"] == [{"description": "One\nTwo", "projects": ["A", "B"]}]
    assert resume["skills"] == [{"name": "Welding"}, {"name": "Statics"}]


async def test_empty_entries_are_left_out(monkeypatch):
    app, api, saved = editor(monkeypatch, {"update_credentials": answer(200, json=account())}, member())

    await fetched(app, "POST", "/profile/edit", form(entry_form("experience", "aa", name=" ", technologies=" , "),
                                                     entry_form("projects", "bb", kept='{"x": 1}'),
                                                     entry_form("education", "cc", kept="not json"),
                                                     display_name="Alice"))

    resume = json.loads(sent(api)["profed_resume"])
    assert (resume["experience"], resume["projects"], resume["education"]) == ([], [{"x": 1}], [])


async def test_broken_references_are_not_sent(monkeypatch):
    app, api, saved = editor(monkeypatch, {"update_credentials": answer(200, json=account())}, member())

    await fetched(app, "POST", "/profile/edit", form(display_name="Alice", references='{"not": "a list"}'))

    assert json.loads(sent(api)["profed_resume"])["references"] == []


async def test_only_switches_that_changed_are_sent(monkeypatch):
    app, api, saved = editor(monkeypatch, {"update_credentials": answer(200, json=account())}, member())

    await fetched(app, "POST", "/profile/edit", form(display_name="Alice",
                                                     locked="on",
                                                     shown_locked="true",
                                                     bot="on",
                                                     shown_bot="false",
                                                     shown_discoverable="true"))

    payload = sent(api)
    assert ("locked" in payload, payload.get("bot"), payload.get("discoverable")) == (False, "true", "false")


async def test_a_saved_profile_is_shown_from_the_answer(monkeypatch):
    app, api, saved = editor(monkeypatch,
                             {"update_credentials": answer(200, json=account(display_name="Alice Answered"))},
                             member())

    response = await fetched(app, "POST", "/profile/edit", form(display_name="Alice"))
    soup = page(response)

    assert response.status_code == 200
    assert soup.select("form")[0]["id"] == "profile-editor"
    assert soup.select(".saved")[0].get_text() == "Profile saved."
    assert value(soup, r"^display_name$") == ["Alice Answered"]
    assert saved == []


async def test_the_first_save_waits_for_the_account(monkeypatch):
    app, api, saved = editor(monkeypatch, {"update_credentials": answer(202)}, pending())

    response = await fetched(app, "POST", "/profile/edit", form(display_name="Alice"))
    waiting = page(response).select("[hx-get]")[0]

    assert response.status_code == 200
    assert waiting["hx-get"] == "/profile/edit/created?attempt=1"
    assert waiting["hx-trigger"] == "load delay:250ms"
    assert "Creating your profile" in waiting.get_text()


async def test_an_invalid_profile_comes_back_with_its_values(monkeypatch):
    app, api, saved = editor(monkeypatch, {"update_credentials": answer(422, json={"error": "invalid_resume"})},
                             member())

    response = await fetched(app, "POST", "/profile/edit", form(entry_form("experience", "aa", name="Engineer"),
                                                                display_name="Alice",
                                                                locked="on",
                                                                shown_locked="false"))
    soup = page(response)

    assert response.status_code == 422
    assert "check" in soup.select(".error")[0].get_text()
    assert value(soup, r"^display_name$") == ["Alice"]
    assert value(soup, r"^experience\[\w+\]\[name\]$") == ["Engineer"]
    assert soup.select('input[name="locked"]')[0].has_attr("checked")
    assert value(soup, r"^shown_locked$") == ["false"]


async def test_a_failing_server_keeps_the_form(monkeypatch):
    app, api, saved = editor(monkeypatch, {"update_credentials": answer(502)}, member())

    response = await fetched(app, "POST", "/profile/edit", form(display_name="Alice"))

    assert response.status_code == 502
    assert "Could not save" in page(response).select(".error")[0].get_text()
    assert value(page(response), r"^display_name$") == ["Alice"]


async def test_a_pending_session_may_save(monkeypatch):
    app, api, saved = editor(monkeypatch, {"update_credentials": answer(202)}, pending())

    await fetched(app, "POST", "/profile/edit", form(display_name="Alice"))

    assert sent(api)["display_name"] == "Alice"


async def test_a_new_entry_comes_with_a_fresh_token(monkeypatch):
    app, api, saved = editor(monkeypatch, {}, member())

    first = page(await fetched(app, "GET", "/profile/edit/entry/experience"))
    second = page(await fetched(app, "GET", "/profile/edit/entry/experience"))

    assert value(first, r"^experience\[\w+\]\[name\]$") == [""]
    assert value(first, r"^experience\[\w+\]\[projects\]$") == [""]
    assert first.select("[data-remove-entry]") != []
    assert first.select("input")[0]["name"] != second.select("input")[0]["name"]


async def test_new_entries_exist_for_every_section(monkeypatch):
    app, api, saved = editor(monkeypatch, {}, member())

    shown = [(section, value(page(await fetched(app, "GET", f"/profile/edit/entry/{section}")), r"\[name\]$"))
             for section in ("education", "projects", "field")]

    assert shown == [("education", [""]), ("projects", [""]), ("field", [""])]


async def test_an_unknown_section_has_no_entries(monkeypatch):
    app, api, saved = editor(monkeypatch, {}, member())

    response = await fetched(app, "GET", "/profile/edit/entry/skills")

    assert response.status_code == 404


async def test_a_created_account_settles_the_session_and_opens_the_profile(monkeypatch):
    app, api, saved = editor(monkeypatch, {"verify_credentials": answer(200, json=account())}, pending())

    response = await fetched(app, "GET", "/profile/edit/created?attempt=3")

    assert response.headers["HX-Redirect"] == "/@alice"
    assert saved == [{"token": "tok",
                      "username": "alice",
                      "acct": "alice",
                      "posting": {"visibility": "unlisted", "language": "de"}}]


async def test_a_missing_account_keeps_waiting(monkeypatch):
    app, api, saved = editor(monkeypatch, {}, pending())

    waiting = page(await fetched(app, "GET", "/profile/edit/created?attempt=3")).select("[hx-get]")[0]

    assert waiting["hx-get"] == "/profile/edit/created?attempt=4"
    assert waiting["hx-trigger"] == "load delay:2000ms"


async def test_waiting_ends_with_a_hint(monkeypatch):
    app, api, saved = editor(monkeypatch, {}, pending())

    soup = page(await fetched(app, "GET", "/profile/edit/created?attempt=20"))

    assert soup.select("[hx-get]") == []
    assert "reload" in soup.get_text().lower()


def acting_for_amce():
    return {"username": "amce_", "acct": "amce_", "token": "t-amce", "acting": "o1"}


async def test_acting_for_an_organization_opens_its_editor(monkeypatch):
    app, api, saved = editor(monkeypatch, {}, acting_for_amce())

    response = await fetched(app, "GET", "/profile/edit")

    assert (response.status_code, response.headers["location"]) == (303, "/organizations/o1/edit")
    assert api.calls == []


async def test_acting_for_an_organization_saves_no_personal_profile(monkeypatch):
    app, api, saved = editor(monkeypatch, {}, acting_for_amce())

    response = await fetched(app, "POST", "/profile/edit", {"display_name": "Alice"})

    assert (response.status_code, response.headers["hx-redirect"]) == (403, "/organizations/o1/edit")
    assert api.calls == []

