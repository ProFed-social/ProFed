# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from typing import NoReturn, Optional
from urllib.parse import quote, urlencode

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from profed.identity import acct_from_username

from .api_client import api_client
from .auth import known_as, page_context, requires_login, save_session
from .errors import ClientError, ClientRoute, described
from .organization_editor import details_of
from .organizations import explanation, founding_errors
from .templating import environment


router = APIRouter(route_class=ClientRoute)


def failed(status_code: int) -> NoReturn:
    raise described(status_code)


def refused() -> NoReturn:
    raise ClientError(403,
                      "You cannot manage this organization",
                      "Its owner and its managers manage an organization, and they or the moderators hand it over "
                      "or delete it.",
                      "/organizations")


def problems() -> dict[str, str]:
    return {**founding_errors(),
            "unknown_user": "There is no person with that user name on this instance.",
            "unknown_role": "There is no such role.",
            "already_owner": "That is the owner already.",
            "unknown_organization": "There is no organization with that handle on this instance.",
            "circular": "That organization is part of this one, or an open offer would make it so.",
            "moderation_organization": "The moderation organization can neither be renamed, handed over nor deleted.",
            "same_name": "That is the handle already.",
            "not_understood": "Please confirm that you know there is no quick way back."}


def address(organization_id: str, *rest: str) -> str:
    return "/".join(["/api/profed/organizations", *[quote(part, safe="") for part in (organization_id, *rest)]])


def managing(organization_id: str, **query: str) -> str:
    return f"/organizations/{quote(organization_id, safe='')}/manage" + (f"?{urlencode(query)}" if query else "")


def lock_period(days: float) -> Optional[str]:
    return {0.0: None, 1.0: "a day", 365.0: "a year"}.get(float(days), f"{days:g} days")


def people(details: dict, role: str) -> list[dict]:
    return [entry for entry in details.get("roles", []) if entry["role"] == role]


async def page(request: Request,
               session: dict,
               organization_id: str,
               status_code: int = 200,
               notice: Optional[str] = None,
               error: Optional[str] = None,
               attempted: Optional[str] = None) -> HTMLResponse:
    async def rendered(details: dict) -> HTMLResponse:
        template = environment().get_template("organization_manage.html")
        return HTMLResponse(template.render(organization=details,
                                            members=people(details, "member"),
                                            managers=people(details, "manager"),
                                            lock=lock_period(details["name_lock_days"]),
                                            attempted=attempted,
                                            notice=notice,
                                            error=error,
                                            **(await page_context(request, session))),
                            status_code=status_code)

    async def permitted(details: dict) -> HTMLResponse:
        return await rendered(details) if {"manage", "dispose"} & set(details["rights"]) else refused()

    return await permitted(await details_of(organization_id, session["token"]))


async def acted(request: Request,
                session: dict,
                organization_id: str,
                response,
                done: str,
                attempted: Optional[str] = None):
    def detail_of():
        return response.json().get("detail") if response.status_code in (404, 409, 422) else None

    async def explained(reason: Optional[str]):
        return (await page(request, session, organization_id, response.status_code, error=reason, attempted=attempted)
                if reason is not None else
                failed(response.status_code))

    return (RedirectResponse(done, status_code=303)
            if response.status_code in (200, 202, 204) else
            await explained(explanation(detail_of(), problems())))


def username_in(form, field: str = "username") -> str:
    return str(form.get(field, "")).strip().lstrip("@")


@router.get("/organizations/{organization_id}/manage", response_class=HTMLResponse)
@requires_login
async def manage(request: Request,
                 organization_id: str,
                 session,
                 saved: str = "",
                 founded: str = "",
                 renamed: str = ""):
    def notice() -> Optional[str]:
        return (f"@{founded} is being set up and shows up here in a moment." if founded else
                f"The handle is changing to @{renamed}. The page shows it in a moment." if renamed else
                "Saved. The page shows the change in a moment." if saved else
                None)

    return await page(request, session, organization_id, notice=notice())


@router.post("/organizations/{organization_id}/roles/{role}")
@requires_login
async def grant(request: Request, organization_id: str, role: str, session):
    async def sent(user: str):
        return await acted(request,
                           session,
                           organization_id,
                           await api_client().request("PUT",
                                                      address(organization_id, "roles", user, role),
                                                      token=session["token"]),
                           managing(organization_id, saved="1"))

    return await sent(username_in(await request.form()))


@router.post("/organizations/{organization_id}/roles/{role}/{user}/remove")
@requires_login
async def revoke(request: Request, organization_id: str, role: str, user: str, session):
    return await acted(request,
                       session,
                       organization_id,
                       await api_client().request("DELETE",
                                                  address(organization_id, "roles", user, role),
                                                  token=session["token"]),
                       managing(organization_id, saved="1"))


@router.post("/organizations/{organization_id}/suborganizations")
@requires_login
async def found_below(request: Request, organization_id: str, session):
    async def answered(response):
        return await acted(request,
                           session,
                           organization_id,
                           response,
                           managing(organization_id, founded=response.json()["handle"])
                           if response.status_code == 202 else
                           "")

    async def sent(values: dict):
        return await answered(await api_client().post("/api/profed/organizations",
                                                      data={**values, "parent": organization_id},
                                                      token=session["token"]))

    def values(form) -> dict:
        return {key: str(form.get(key, "")).strip() for key in ("name", "display_name")}

    return await sent(values(await request.form()))


@router.post("/organizations/{organization_id}/rename")
@requires_login
async def rename(request: Request, organization_id: str, session):
    async def remembered(handle: str) -> str:
        if session.get("acting") == organization_id:
            await save_session(request, known_as(session, handle, acct_from_username(handle)))
        return managing(organization_id, renamed=handle)

    async def answered(response, name: str):
        return await acted(request,
                           session,
                           organization_id,
                           response,
                           await remembered(response.json()["handle"]) if response.status_code == 202 else "",
                           name)

    async def sent(name: str):
        return await answered(await api_client().request("PUT",
                                                         address(organization_id, "name"),
                                                         data={"name": name},
                                                         token=session["token"]),
                              name)

    async def unconfirmed(name: str):
        return await page(request, session, organization_id, 422, error=problems()["not_understood"], attempted=name)

    async def confirmed(form):
        return await (sent if form.get("understood") == "yes" else unconfirmed)(str(form.get("name", "")).strip())

    return await confirmed(await request.form())


@router.post("/organizations/{organization_id}/transfer")
@requires_login
async def offer(request: Request, organization_id: str, session):
    async def sent(recipient: str):
        return await acted(request,
                           session,
                           organization_id,
                           await api_client().post(address(organization_id, "transfer"),
                                                   data={"to": recipient},
                                                   token=session["token"]),
                           managing(organization_id, saved="1"))

    return await sent(username_in(await request.form(), "to"))


@router.post("/organizations/{organization_id}/transfer/withdraw")
@requires_login
async def withdraw(request: Request, organization_id: str, session):
    return await acted(request,
                       session,
                       organization_id,
                       await api_client().request("DELETE",
                                                  address(organization_id, "transfer"),
                                                  token=session["token"]),
                       managing(organization_id, saved="1"))


@router.post("/organizations/{organization_id}/delete")
@requires_login
async def delete(request: Request, organization_id: str, session):
    async def sent(details: dict):
        return await acted(request,
                           session,
                           organization_id,
                           await api_client().request("DELETE", address(organization_id), token=session["token"]),
                           "/organizations?" + urlencode({"deleted": details["handle"]}))

    return await sent(await details_of(organization_id, session["token"]))

