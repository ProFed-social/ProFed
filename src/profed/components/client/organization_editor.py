# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio
from typing import NoReturn, Optional
from urllib.parse import quote
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse

from profed.models.organization import credits_members

from . import pictures
from .api_client import api_client
from .auth import page_context, requires_login, save_session
from .errors import ClientError, ClientRoute, described
from .profile_editor import field_shown, grouped
from .templating import environment


router = APIRouter(route_class=ClientRoute)


def sizes() -> tuple[tuple[str, str], ...]:
    return (("1", "1 employee"),
            ("2-10", "2–10 employees"),
            ("11-50", "11–50 employees"),
            ("51-200", "51–200 employees"),
            ("201-500", "201–500 employees"),
            ("501-1000", "501–1,000 employees"),
            ("1001-5000", "1,001–5,000 employees"),
            ("5001-10000", "5,001–10,000 employees"),
            ("10001+", "10,001+ employees"))


def kinds() -> tuple[tuple[str, str], ...]:
    return (("public_company", "Public company"),
            ("privately_held", "Privately held"),
            ("self_employed", "Self-employed"),
            ("partnership", "Partnership"),
            ("nonprofit", "Nonprofit"),
            ("government_agency", "Government agency"),
            ("educational", "Educational institution"),
            ("department", "Department or team"),
            ("brand", "Brand or initiative"))


def address_keys() -> tuple[str, ...]:
    return ("name", "street", "postal_code", "locality", "region", "country")


def texts() -> tuple[str, ...]:
    return ("display_name", "note", "slogan", "industry", "size", "kind", "founded", "specialities")


def lists() -> tuple[str, ...]:
    return ("industries", "countries", "languages")


def path_in(nodes: list[dict], code: str) -> list[str]:
    def through(node: dict) -> list[str]:
        below = [] if node["code"] == code else path_in(node["children"], code)
        return [node["code"]] if node["code"] == code else [node["code"], *below] if below else []

    return next((found for found in map(through, nodes) if found), [])


def editable_of(profile: dict) -> dict:
    return {"display_name": profile.get("name") or "",
            "note": profile.get("note") or "",
            "slogan": profile.get("slogan") or "",
            "industry": profile.get("industry") or "",
            "size": profile.get("size") or "",
            "kind": profile.get("kind") or "",
            "founded": str(profile.get("founded") or ""),
            "specialities": "\n".join(profile.get("specialities") or []),
            "languages": list(profile.get("languages") or []),
            "fields": [{"name": field["name"], "value": field["value"]} for field in profile.get("fields") or []],
            "locations": [{**{key: location.get(key) or "" for key in address_keys()},
                           "headquarters": bool(location.get("headquarters"))}
                          for location in profile.get("locations") or []],
            **{kind: profile.get(kind) for kind in pictures.kinds()},
            "credit_members": credits_members(profile)}


def editable_from(form) -> dict:
    def text(name: str) -> str:
        return str(form.get(name, "")).replace("\r\n", "\n").strip()

    def filled(group: dict, keys: tuple[str, ...]) -> bool:
        return any(group.get(key, "").strip() for key in keys)

    return {**{name: text(name) for name in texts()},
            "languages": [str(code) for code in form.getlist("languages") if str(code).strip()],
            "fields": [{"name": group.get("name", "").strip(), "value": group.get("value", "").strip()}
                       for group in grouped(form, "field")
                       if filled(group, ("name", "value"))],
            "locations": [{**{key: group.get(key, "").strip() for key in address_keys()},
                           "headquarters": group.get("token") == text("headquarters")}
                          for group in grouped(form, "location")
                          if filled(group, address_keys())],
            **{kind: text(f"shown_{kind}") or None for kind in pictures.kinds()},
            "credit_members": bool(text("credit_members"))}


def blank_location() -> dict:
    return {**{key: "" for key in address_keys()}, "headquarters": False}


def payload(values: dict) -> dict[str, str]:
    def location_parts(index: int, location: dict) -> dict[str, str]:
        return {**{f"locations[{index}][{key}]": location[key] for key in address_keys()},
                f"locations[{index}][headquarters]": "true" if location["headquarters"] else "false"}

    return {**{name: values[name] for name in texts()},
            "languages": ",".join(values["languages"]),
            **{f"fields_attributes[{index}][{part}]": field[part]
               for index, field in enumerate([*values["fields"], {"name": "", "value": ""}])
               for part in ("name", "value")},
            **{key: value
               for index, location in enumerate([*values["locations"], blank_location()])
               for key, value in location_parts(index, location).items()},
            "credit_members": "true" if values["credit_members"] else "false"}


def location_shown(location: dict) -> dict:
    return {"token": uuid4().hex,
            **{key: location.get(key) or "" for key in address_keys()},
            "headquarters": bool(location.get("headquarters"))}


def shown(values: dict) -> dict:
    return {**values,
            "fields": [field_shown(field) for field in values["fields"]],
            "locations": [location_shown(location) for location in values["locations"]]}


def failed(status_code: int) -> NoReturn:
    raise described(status_code)


def refused() -> NoReturn:
    raise ClientError(403,
                      "You cannot edit this organization",
                      "Only the owner and the members edit the profile of an organization.",
                      "/organizations")


async def details_of(organization_id: str, token: str) -> dict:
    def answered(response) -> dict:
        return response.json() if response.status_code == 200 else failed(response.status_code)

    return answered(await api_client().get(f"/api/profed/organizations/{quote(organization_id, safe='')}", token=token))


async def listed(name: str) -> list[dict]:
    def answered(response) -> list[dict]:
        return response.json() if response.status_code == 200 else failed(response.status_code)

    return answered(await api_client().get(f"/api/profed/{name}"))


async def choices() -> dict[str, list[dict]]:
    return dict(zip(lists(), await asyncio.gather(*map(listed, lists()))))


def languages_of(offered: list[dict], chosen: list[str]) -> list[dict]:
    return sorted(({**language, "checked": language["code"] in chosen} for language in offered),
                  key=lambda language: not language["checked"])


def rendered(name: str, **context) -> str:
    return environment().get_template(name).render(sizes=sizes(), kinds=kinds(), **context)


def problem(response) -> str:
    return (pictures.problem(response) or
            ("Some entries could not be read. Please check them and save again."
             if response.status_code == 422 else
             "You can no longer edit this organization."
             if response.status_code in (403, 404) else
             "Could not save the profile. Please try again."))


def editor_context(details: dict, values: dict, offered: dict[str, list[dict]]) -> dict:
    return {"organization": details,
            "values": values,
            "industries": offered["industries"],
            "countries": offered["countries"],
            "languages": languages_of(offered["languages"], values["languages"]),
            "opened": path_in(offered["industries"], values["industry"])[:-1]}


@router.get("/organizations/{organization_id}/edit", response_class=HTMLResponse)
@requires_login
async def edit(request: Request, organization_id: str, session):
    async def page(details: dict, offered: dict[str, list[dict]]) -> HTMLResponse:
        return HTMLResponse(rendered("organization_edit.html",
                                     **editor_context(details, shown(editable_of(details["profile"])), offered),
                                     picture_limit=await pictures.size_limit(api_client()),
                                     **(await page_context(request, session))))

    async def opened(details: dict, offered: dict[str, list[dict]]) -> HTMLResponse:
        return await page(details, offered) if "edit" in details["rights"] else refused()

    return await opened(*await asyncio.gather(details_of(organization_id, session["token"]), choices()))


@router.post("/organizations/{organization_id}/edit", response_class=HTMLResponse)
@requires_login
async def save(request: Request, organization_id: str, session):
    def rendered_form(details: dict, values: dict, offered: dict, status_code: int = 200, **flags) -> HTMLResponse:
        return HTMLResponse(rendered("organization_editor_form.html",
                                     **editor_context(details, values, offered),
                                     **flags),
                            status_code=status_code)

    async def acting_identity(details: dict, form) -> Optional[dict]:
        async def remembered(following: dict) -> dict:
            await save_session(request, following)
            return following

        def account() -> dict:
            return {**details["profile"], "display_name": details["profile"]["name"] or details["handle"]}

        return (await remembered(pictures.after_saving(session, form, account()))
                if session.get("acting") == organization_id else
                None)

    async def finished(details: dict, form, offered: dict) -> HTMLResponse:
        return rendered_form(details,
                             shown(editable_of(details["profile"])),
                             offered,
                             saved=True,
                             picture_limit=await pictures.size_limit(api_client()),
                             identity=await acting_identity(details, form))

    async def answered(form, response, offered: dict) -> HTMLResponse:
        return (await finished(response.json(), form, offered)
                if response.status_code == 200 else
                rendered_form({"id": organization_id},
                              shown(editable_from(form)),
                              offered,
                              response.status_code,
                              error=problem(response)))

    async def patched(form):
        return await api_client().patch(f"/api/profed/organizations/{quote(organization_id, safe='')}",
                                        token=session["token"],
                                        **await pictures.with_pictures(form, payload(editable_from(form))))

    async def sent(form) -> HTMLResponse:
        return await answered(form, *await asyncio.gather(patched(form), choices()))

    return await sent(await pictures.received(request))


@router.get("/organizations/editor/entry/{section}", response_class=HTMLResponse)
@requires_login
async def entry(request: Request, section: str, session):
    def unknown() -> NoReturn:
        raise HTTPException(status_code=404, detail="unknown_section")

    async def blank() -> HTMLResponse:
        return (HTMLResponse(rendered("organization_editor_entry.html", section=section, item=field_shown({})))
                if section == "field" else
                HTMLResponse(rendered("organization_editor_entry.html",
                                      section=section,
                                      item=location_shown({}),
                                      countries=await listed("countries"))))

    return await blank() if section in ("field", "location") else unknown()

