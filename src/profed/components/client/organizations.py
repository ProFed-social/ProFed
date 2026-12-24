# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio
from datetime import datetime
from typing import NoReturn, Optional
from urllib.parse import quote, urlencode

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from .api_client import api_client
from .auth import page_context, requires_login
from .errors import ClientRoute, described
from .templating import environment


router = APIRouter(route_class=ClientRoute)


def failed(status_code: int) -> NoReturn:
    raise described(status_code)


def answered(response):
    return response.json() if response.status_code == 200 else failed(response.status_code)


def acts(organization: dict) -> bool:
    return bool({"owner", "member"} & set(organization["roles"]))


def manages(organization: dict) -> bool:
    return bool({"owner", "manager"} & set(organization["roles"]))


def founding_errors() -> dict[str, str]:
    return {"name_taken": "This handle is taken.",
            "invalid_name": "A handle uses lowercase letters, digits, hyphens and underscores and starts and ends with "
                            "a letter or digit.",
            "reserved_name": "This handle is reserved."}


def explanation(detail, known: dict[str, str]) -> Optional[str]:
    def locked() -> str:
        return f"This handle was given up and stays locked until {datetime.fromisoformat(detail['until']):%Y-%m-%d}."

    return (known.get(detail)
            if isinstance(detail, str) else
            locked()
            if isinstance(detail, dict) and detail.get("error") == "name_locked" else
            None)


def detail_of(response):
    return response.json().get("detail") if response.status_code in (409, 422) else None


def blank() -> dict:
    return {"founded": None,
            "deleted": None,
            "accepted": None,
            "error": None,
            "values": {"name": "", "display_name": ""}}


def presented(offer: dict, refused: dict) -> dict:
    def answered(organization: dict, continued: str) -> dict:
        return {**offer,
                "continued": continued,
                "moves": organization["handle"] != organization["segment"] + continued,
                "name": organization["segment"],
                "error": None,
                **(refused if refused.get("organization_id") == organization["id"] else {})}

    return answered(offer["organization"], f".{offer['to']['handle']}" if "organization" in offer["to"] else "_")


async def page(request: Request, session: dict, shown: dict, status_code: int = 200) -> HTMLResponse:
    async def listed(path: str) -> list:
        return answered(await api_client().get(path, token=session["token"]))

    def pending(founded: Optional[str], organizations: list) -> Optional[str]:
        return None if founded in {organization["handle"] for organization in organizations} else founded

    async def context(organizations: list, offers: list) -> dict:
        return {**blank(),
                **shown,
                "founded": pending(shown.get("founded"), organizations),
                "organizations": [{**organization, "acts": acts(organization), "manages": manages(organization)}
                                  for organization in organizations],
                "offers": [presented(offer, shown.get("refused", {})) for offer in offers],
                **await page_context(request, session)}

    def rendered(values: dict) -> HTMLResponse:
        return HTMLResponse(environment().get_template("organizations.html").render(**values), status_code=status_code)

    return rendered(await context(*await asyncio.gather(listed("/api/profed/organizations"),
                                                        listed("/api/profed/organizations/offers"))))


@router.get("/organizations", response_class=HTMLResponse)
@requires_login
async def organizations(request: Request, session, founded: str = "", deleted: str = "", accepted: str = ""):
    return await page(request,
                      session,
                      {"founded": founded or None, "deleted": deleted or None, "accepted": accepted or None})


@router.post("/organizations", response_class=HTMLResponse)
@requires_login
async def found(request: Request, session):
    def refused(explained: Optional[str], status_code: int, values: dict) -> dict:
        return {"error": explained, "values": values} if explained is not None else failed(status_code)

    async def answered_with(response, values: dict):
        return (RedirectResponse("/organizations?" + urlencode({"founded": response.json()["handle"]}), status_code=303)
                if response.status_code == 202 else
                await page(request,
                           session,
                           refused(explanation(detail_of(response), founding_errors()), response.status_code, values),
                           response.status_code))

    async def sent(values: dict):
        return await answered_with(await api_client().post("/api/profed/organizations",
                                                           data=values,
                                                           token=session["token"]),
                                   values)

    form = await request.form()
    return await sent({key: str(form.get(key, "")).strip() for key in ("name", "display_name")})


def answering(organization_id: str, answer: str) -> str:
    return f"/api/profed/organizations/{quote(organization_id, safe='')}/transfer/{answer}"


@router.post("/organizations/{organization_id}/transfer/accept", response_class=HTMLResponse)
@requires_login
async def accept(request: Request, organization_id: str, session):
    async def refused(explained: Optional[str], status_code: int, name: str):
        return (await page(request,
                           session,
                           {"refused": {"organization_id": organization_id, "error": explained, "name": name}},
                           status_code)
                if explained is not None else
                failed(status_code))

    def arriving(handle: str) -> RedirectResponse:
        return RedirectResponse("/organizations?" + urlencode({"accepted": handle}), status_code=303)

    async def answered_with(response, name: str):
        return (arriving(response.json()["handle"])
                if response.status_code == 202 else
                await refused(explanation(detail_of(response), founding_errors()), response.status_code, name))

    async def sent(name: str):
        return await answered_with(await api_client().post(answering(organization_id, "accept"),
                                                           data={"name": name},
                                                           token=session["token"]),
                                   name)

    return await sent(str((await request.form()).get("name", "")).strip())


@router.post("/organizations/{organization_id}/transfer/decline")
@requires_login
async def decline(request: Request, organization_id: str, session):
    response = await api_client().post(answering(organization_id, "decline"), token=session["token"])
    return (RedirectResponse("/organizations", status_code=303)
            if response.status_code == 202 else
            failed(response.status_code))

