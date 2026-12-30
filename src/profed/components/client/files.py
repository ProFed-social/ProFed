# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from typing import Optional

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

from .api_client import api_client
from .auth import page_context, requires_login
from .errors import ClientRoute
from .paging import fetched
from .statuses import checked
from .templating import environment


router = APIRouter(route_class=ClientRoute)


def changed() -> dict[str, str]:
    return {"HX-Trigger": "files-changed"}


def page_query(*, unused: bool) -> str:
    return f"limit=40&unused={str(unused).lower()}"


async def totals_for(token: str) -> dict:
    return checked(await api_client().get("/api/profed/media/totals", token=token),
                   "fetching the totals of the files",
                   "files not found").json()


async def deleted(path: str, token: str) -> dict:
    return checked(await api_client().request("DELETE", path, token=token),
                   f"deleting {path}",
                   "deleting failed").json()


@router.get("/files", response_class=HTMLResponse)
@requires_login
async def files(request: Request, session, *, unused: bool = False):
    found, following = await fetched(api_client,
                                     "/api/profed/media",
                                     page_query(unused=unused),
                                     session["token"],
                                     "files")

    return HTMLResponse(environment().get_template("files.html")
                        .render(files=found,
                                following=following,
                                unused=unused,
                                totals=await totals_for(session["token"]),
                                **(await page_context(request, session))))


@router.get("/files/more", response_class=HTMLResponse)
@requires_login
async def more(request: Request, session, following: Optional[str] = None):
    found, further = await fetched(api_client,
                                   "/api/profed/media",
                                   following or page_query(unused=False),
                                   session["token"],
                                   "files")

    return HTMLResponse(environment().get_template("files_page.html").render(files=found, following=further))


@router.get("/files/totals", response_class=HTMLResponse)
@requires_login
async def totals(request: Request, session):
    return HTMLResponse(environment().get_template("files_totals.html")
                        .render(totals=await totals_for(session["token"])))


@router.delete("/files/unused", response_class=HTMLResponse)
@requires_login
async def delete_unused(request: Request, session):
    return HTMLResponse(environment().get_template("files_deleted.html")
                        .render(deleted=await deleted("/api/profed/media/unused", session["token"])),
                        headers=changed())


@router.delete("/files/{file_id}", response_class=HTMLResponse)
@requires_login
async def delete(request: Request, session, file_id: str):
    await deleted(f"/api/v1/media/{file_id}", session["token"])

    return HTMLResponse("", headers=changed())

