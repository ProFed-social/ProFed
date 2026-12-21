# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import logging
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, Response

from profed.models.organization import credits_members

from .api_client import api_client
from .auth import page_context, requires_login
from .errors import ClientRoute
from .posting import attachment_entry, failed, language_entry, media_ids, warning_entry
from .templating import environment

logger = logging.getLogger(__name__)
router = APIRouter(route_class=ClientRoute)


@router.post("/compose", response_class=HTMLResponse)
@requires_login
async def compose(request: Request,
                  session,
                  status: Annotated[str, Form()],
                  in_reply_to_id: Annotated[str, Form()] = "",
                  visibility: Annotated[str, Form()] = "public",
                  spoiler_text: Annotated[str, Form()] = "",
                  language: Annotated[str, Form()] = ""):
    def posted(response):
        if response.status_code != 200:
            logger.warning("posting a status failed: %s %s", response.status_code, response.text)
            raise failed(response)

        return response

    async def shown(created: dict) -> HTMLResponse:
        return HTMLResponse(environment().get_template("status.html").render(status=created,
                                                                             **(await page_context(request, session))),
                            headers={"Profed-Posted": created.get("uri") or ""})

    return await shown(posted(await api_client().post("/api/v1/statuses",
                                                      json={"status": status,
                                                            "visibility": visibility,
                                                            **({"in_reply_to_id": in_reply_to_id}
                                                               if in_reply_to_id else
                                                               {}),
                                                            **warning_entry(spoiler_text),
                                                            **language_entry(language),
                                                            **attachment_entry(await media_ids(request,
                                                                                               session["token"]))},
                                                      token=session["token"])).json())


@router.get("/compose/acting", response_class=HTMLResponse)
@requires_login
async def acting(request: Request, session):
    def line(profile: dict) -> HTMLResponse:
        return HTMLResponse(environment().get_template("compose_acting.html").render(name=session.get("display_name") or
                                                                                          session["username"],
                                                                                     picture=session.get("avatar"),
                                                                                     credited=credits_members(profile)))

    def answered(response) -> Response:
        return line(response.json()["profile"]) if response.status_code == 200 else Response(status_code=204)

    async def asked(organization: str) -> Response:
        return answered(await api_client().get(f"/api/profed/organizations/{quote(organization, safe='')}",
                                               token=session["token"]))

    return await asked(session["acting"]) if session.get("acting") else Response(status_code=204)

