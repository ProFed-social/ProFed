# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from typing import NoReturn
from urllib.parse import quote

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

from .api_client import api_client
from .auth import page_context
from .errors import ClientError, ClientRoute
from .templating import environment


router = APIRouter(route_class=ClientRoute)


def expired() -> NoReturn:
    raise ClientError(404,
                      "This sign-in has expired",
                      "The choice of whom to sign in as is open for a few minutes and can be made once. "
                      "Start the sign-in again from where you began it.")


def offered(response) -> dict:
    return expired() if response.status_code == 404 else response.raise_for_status().json()


@router.get("/sign-in-as")
async def sign_in_as(request: Request, choice: str = ""):
    choices = offered(await api_client().get(f"/oauth/choices/{quote(choice, safe='')}"))
    template = environment().get_template("sign_in_as.html")
    return HTMLResponse(template.render(application=choices["application"],
                                        identities=choices["identities"],
                                        choice=choice,
                                        **(await page_context(request))))

