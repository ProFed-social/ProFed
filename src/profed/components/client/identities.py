# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from typing import NoReturn
from urllib.parse import quote

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from .api_client import api_client
from .auth import opened_session, person_of, requires_login, revoked, save_session
from .errors import ClientError, ClientRoute, described
from .templating import environment


router = APIRouter(route_class=ClientRoute)


def refused() -> NoReturn:
    raise ClientError(403,
                      "You cannot act for this organization",
                      "Only its owner and its members act for an organization. Your role may have changed since "
                      "the list was shown.",
                      "/organizations")


def failed(status_code: int) -> NoReturn:
    raise described(status_code)


def answered(response):
    return (response.json() if response.status_code == 200 else
            refused() if response.status_code in (403, 404) else
            failed(response.status_code))


async def organization_token(organization_id: str, person_token: str) -> str:
    response = await api_client().post(f"/api/profed/organizations/{quote(organization_id, safe='')}/token",
                                       token=person_token)
    return answered(response)["access_token"]


async def switched(session: dict, identity: str) -> dict:
    person = person_of(session)

    async def acting(token: str) -> dict:
        return {**await opened_session(token),
                "person": {key: person[key] for key in ("username", "acct", "token")},
                "acting": identity}

    return (await opened_session(person["token"])
            if identity == "person" else
            await acting(await organization_token(identity, person["token"])))


@router.get("/identities", response_class=HTMLResponse)
@requires_login
async def identities(request: Request, session):
    def listed(others: list[dict]) -> HTMLResponse:
        return HTMLResponse(environment().get_template("identities.html").render(identities=others))

    response = await api_client().get("/api/profed/identities", token=session["token"])
    return listed([identity for identity in answered(response) if not identity["active"]])


@router.post("/identities")
@requires_login
async def switch(request: Request, session):
    replacement = await switched(session, str((await request.form()).get("identity", "")))

    if session.get("acting"):
        await revoked(session["token"])
    await save_session(request, replacement)

    return RedirectResponse("/", status_code=303)

