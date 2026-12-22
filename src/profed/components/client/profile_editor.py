# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import json
import re
from functools import wraps
from typing import NoReturn, Optional
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, Response

from . import pictures
from .api_client import api_client
from .auth import page_context, posting_defaults, redirected, requires_session, save_session, signed_in_account
from .errors import ClientRoute
from .templating import environment


router = APIRouter(route_class=ClientRoute)


def switches() -> tuple[str, ...]:
    return ("locked", "bot", "discoverable")


def sections() -> tuple[str, ...]:
    return ("experience", "education", "projects")


def texts() -> tuple[str, ...]:
    return ("name", "organization", "start", "end", "url", "description")


def lists(section: str) -> tuple[str, ...]:
    return ("technologies", "projects") if section == "experience" else ("technologies",)


def separator(key: str) -> str:
    return ", " if key == "technologies" else "\n"


def items(text: str, key: str) -> list[str]:
    return [item.strip() for item in (text.split(",") if key == "technologies" else text.splitlines()) if item.strip()]


def parsed(text: str, kind: type):
    try:
        loaded = json.loads(text) if text else kind()
    except ValueError:
        return kind()
    return loaded if isinstance(loaded, kind) else kind()


def editable_of(account: dict) -> dict:
    def source() -> dict:
        return account.get("source") or {}

    return {"display_name": account.get("display_name") or "",
            "note": source().get("note") or "",
            "fields": [{"name": field.get("name", ""), "value": field.get("value", "")}
                       for field in source().get("fields") or []],
            **{kind: account.get(kind) for kind in pictures.kinds()},
            **{switch: bool(account.get(switch)) for switch in switches()},
            "shown": {switch: bool(account.get(switch)) for switch in switches()},
            "resume": source().get("profed_resume") or {}}


def grouped(form, section: str) -> list[dict]:
    def by_token(parts: list[tuple[str, str, str]]) -> list[dict]:
        return [{key: text for token, key, text in parts if token == wanted}
                for wanted in dict.fromkeys(part[0] for part in parts)]

    return by_token([(match.group(1), match.group(2), str(text).replace("\r\n", "\n"))
                     for key, text in form.multi_items()
                     if (match := re.fullmatch(rf"{section}\[(\w+)\]\[(\w+)\]", key))])


def editable_from(form) -> dict:
    def groups(section: str) -> list[dict]:
        return grouped(form, section)

    def entry(section: str, group: dict) -> dict:
        return {key: content
                for key, content in {**parsed(group.get("kept", ""), dict),
                                     **{key: group.get(key, "").strip() for key in texts()},
                                     **{key: items(group.get(key, ""), key) for key in lists(section)}}.items()
                if content not in ("", [])}

    def text(name: str) -> str:
        return str(form.get(name, "")).replace("\r\n", "\n").strip()

    return {"display_name": text("display_name"),
            "note": text("note"),
            "fields": [{"name": group.get("name", "").strip(), "value": group.get("value", "").strip()}
                       for group in groups("field")
                       if group.get("name", "").strip() or group.get("value", "").strip()],
            **{kind: text(f"shown_{kind}") or None for kind in pictures.kinds()},
            **{switch: form.get(switch) is not None for switch in switches()},
            "shown": {switch: form.get(f"shown_{switch}") == "true" for switch in switches()},
            "resume": {**{section: [found for found in (entry(section, group) for group in groups(section)) if found]
                          for section in sections()},
                       "skills": [{"name": skill} for skill in items(text("skills"), "skills")],
                       "references": parsed(text("references"), list)}}


def payload(profile: dict) -> dict[str, str]:
    return {"display_name": profile["display_name"],
            "note": profile["note"],
            **{f"fields_attributes[{index}][{part}]": field[part]
               for index, field in enumerate([*profile["fields"], {"name": "", "value": ""}])
               for part in ("name", "value")},
            **{switch: "true" if profile[switch] else "false"
               for switch in switches()
               if profile[switch] != profile["shown"][switch]},
            "profed_resume": json.dumps(profile["resume"])}


def entry_shown(section: str, item: dict) -> dict:
    return {"token": uuid4().hex,
            **{key: str(item.get(key) or "") for key in texts()},
            **{key: separator(key).join(item.get(key) or []) for key in lists(section)},
            "kept": json.dumps({key: content
                                for key, content in item.items()
                                if key not in (*texts(), *lists(section))})}


def field_shown(field: dict) -> dict:
    return {"token": uuid4().hex, "name": field.get("name", ""), "value": field.get("value", "")}


def shown(profile: dict) -> dict:
    return {"display_name": profile["display_name"],
            "note": profile["note"],
            "fields": [field_shown(field) for field in profile["fields"]],
            **{kind: profile[kind] for kind in pictures.kinds()},
            "switches": {switch: profile[switch] for switch in switches()},
            "shown": profile["shown"],
            **{section: [entry_shown(section, item) for item in profile["resume"].get(section) or []]
               for section in sections()},
            "skills": "\n".join(skill.get("name", "") for skill in profile["resume"].get("skills") or []),
            "references": json.dumps(profile["resume"].get("references") or [])}


def rendered(name: str, **context) -> str:
    return environment().get_template(name).render(**context)


def settled(session: dict, account: dict) -> dict:
    return pictures.after_creating({**{key: content for key, content in session.items() if key != "profile_pending"},
                                    "username": account["username"],
                                    "acct": account["acct"],
                                    "display_name": account.get("display_name") or account["username"],
                                    "avatar": account.get("avatar"),
                                    "posting": posting_defaults(account.get("source") or {})},
                                   account)


async def remembered(request: Request, session: dict) -> dict:
    await save_session(request, session)
    return session


def waiting(attempt: int) -> HTMLResponse:
    def patience() -> Optional[int]:
        return min(250 * 2 ** attempt, 4000) if attempt < 20 else None
    return HTMLResponse(rendered("profile_editor_waiting.html",
                                 delay=patience(),
                                 address=f"/profile/edit/created?attempt={attempt + 1}"))


def as_person(f):
    @wraps(f)
    async def route(*args, **kwargs):
        return (redirected(kwargs["request"], f"/organizations/{kwargs['session']['acting']}/edit", 403)
                if kwargs["session"].get("acting") else
                await f(*args, **kwargs))
    return route


@router.get("/profile/edit", response_class=HTMLResponse)
@requires_session
@as_person
async def edit(request: Request, session):
    async def page(account: Optional[dict], current: dict) -> HTMLResponse:
        return HTMLResponse(rendered("profile_edit.html",
                                     values=shown(editable_of(pictures.current(current, account or {}))),
                                     picture_limit=await pictures.size_limit(api_client()),
                                     **(await page_context(request, current))))

    async def opened(account: Optional[dict]) -> HTMLResponse:
        return await page(account,
                          (await remembered(request, settled(session, account))
                           if account is not None and session.get("profile_pending") else
                           session))

    return await opened(await signed_in_account(session["token"]))


@router.post("/profile/edit", response_class=HTMLResponse)
@requires_session
@as_person
async def save(request: Request, session):
    def rendered_form(values: dict, status_code: int = 200, **flags) -> HTMLResponse:
        return HTMLResponse(rendered("profile_editor_form.html", values=values, **flags), status_code=status_code)

    def problem(response) -> str:
        return (pictures.problem(response) or
                ("Some entries could not be read. Please check them and save again."
                 if response.status_code == 422 else
                 "Could not save your profile. Please try again."))

    async def finished(account: dict, following: dict) -> HTMLResponse:
        return rendered_form(shown(editable_of(pictures.current(following, account))),
                             saved=True,
                             picture_limit=await pictures.size_limit(api_client()),
                             identity=following if following.get("username") else None)

    async def answered(response, form) -> HTMLResponse:
        return (await finished(response.json(),
                               await remembered(request, pictures.after_saving(session, form, response.json())))
                if response.status_code == 200 else
                waiting(0)
                if response.status_code == 202 else
                rendered_form(shown(editable_from(form)), response.status_code, error=problem(response)))

    async def sent(form) -> HTMLResponse:
        return await answered(await api_client().patch("/api/v1/accounts/update_credentials",
                                                       token=session["token"],
                                                       **await pictures.with_pictures(form,
                                                                                      payload(editable_from(form)))),
                              form)

    return await sent(await pictures.received(request))


@router.get("/profile/edit/entry/{section}", response_class=HTMLResponse)
@requires_session
async def entry(request: Request, section: str, session):
    def unknown() -> NoReturn:
        raise HTTPException(status_code=404, detail="unknown_section")

    return HTMLResponse(rendered("profile_editor_entry.html",
                                 section=section,
                                 item=field_shown({}) if section == "field" else entry_shown(section, {}))
                        if section in (*sections(), "field") else
                        unknown())


@router.get("/profile/edit/created", response_class=HTMLResponse)
@requires_session
async def created(request: Request, session, attempt: int = 0):
    def redirected(current: dict) -> Response:
        return Response(headers={"HX-Redirect": f"/@{current['username']}"})

    async def arrived(account: dict) -> Response:
        return redirected(await remembered(request, settled(session, account)))

    async def answered(account: Optional[dict]) -> Response:
        return waiting(attempt) if account is None else await arrived(account)

    return await answered(await signed_in_account(session["token"]))

