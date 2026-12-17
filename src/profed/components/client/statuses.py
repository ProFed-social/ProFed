# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import logging
from functools import cache
from hashlib import sha256
from typing import Annotated, NoReturn, Optional
from urllib.parse import quote

from fastapi import APIRouter, Form, HTTPException, Request, Response
from fastapi.responses import HTMLResponse

from profed.core.config import config
from profed.emoji import grid, tones

from . import discussion
from .api_client import api_client
from .auth import current_user_optional, page_context, requires_login, save_session
from .errors import ClientRoute
from .reactions import after_react, after_unreact, quick_access
from .templating import environment

logger = logging.getLogger(__name__)
router = APIRouter(route_class=ClientRoute)


def checked(response, doing: str, detail: str):
    if response.status_code != 200:
        logger.warning("%s failed: %s %s", doing, response.status_code, response.text)
        raise HTTPException(status_code=response.status_code, detail=detail)

    return response


async def fetched(path: str, token: str) -> dict:
    return checked(await api_client().get(path, token=token), f"fetching {path}", "status not found").json()


async def centered(status_id: str, depth: int, token: str, after: Optional[str] = None) -> dict:
    def paging() -> str:
        return f"&profed_after={quote(after, safe='')}" if after is not None else ""

    def focus_of(status: dict) -> dict:
        return status.get("reblog") or status

    async def around(focus: dict) -> dict:
        return discussion.view(focus,
                               await fetched(f"/api/v1/statuses/{focus['id']}/context?profed_levels={depth}{paging()}",
                                             token),
                               depth)

    return await around(focus_of(await fetched(f"/api/v1/statuses/{status_id}", token)))


@router.get("/statuses/{status_id}", response_class=HTMLResponse)
@requires_login
async def status_page(request: Request, session, status_id: str):
    async def page(depth: int) -> HTMLResponse:
        return HTMLResponse(environment().get_template("status_detail.html")
                            .render(discussion=await centered(status_id, depth, session["token"]),
                                    depth=depth,
                                    **(await page_context(request, session))))

    return await page(discussion.levels(request.cookies.get(discussion.COOKIE)))


@router.get("/statuses/{status_id}/more", response_class=HTMLResponse)
@requires_login
async def more_fragment(request: Request, session, status_id: str, after: str, levels: str):
    async def fragment(depth: int, view: dict) -> HTMLResponse:
        return HTMLResponse(environment().get_template("discussion_more.html")
                            .render(groups=view["groups"],
                                    next=view["next"],
                                    id=status_id,
                                    depth=depth,
                                    **(await page_context(request, session))))

    async def page(depth: int) -> HTMLResponse:
        return await fragment(depth, await centered(status_id, depth, session["token"], after))

    return await page(discussion.levels(levels))


@router.get("/statuses/{status_id}/subtree", response_class=HTMLResponse)
@requires_login
async def subtree_fragment(request: Request, session, status_id: str, level: int):
    async def fragment(view: dict) -> HTMLResponse:
        return HTMLResponse(environment().get_template("discussion_subtree.html")
                            .render(replies=view["replies"],
                                    head=view["focus"]["parts"][0],
                                    count=view["focus"]["count"],
                                    rest=view["rest"],
                                    level=level,
                                    **(await page_context(request, session))))

    return await fragment(await centered(status_id,
                                         max(discussion.levels(request.cookies.get(discussion.COOKIE)) - level, 1),
                                         session["token"],
                                         ""))


@router.get("/arrival", response_class=HTMLResponse)
@requires_login
async def arrival(request: Request,
                  session,
                  uri: str,
                  holder: str,
                  place: str,
                  listed: bool,
                  attempt: int,
                  selected: str = ""):
    def patience() -> Optional[int]:
        return min(250 * 2 ** attempt, 4000) if attempt < 8 else None

    def rendered(**values) -> str:
        return environment().get_template("discussion_arrival.html").render(listed=listed, place=place, **values)

    async def placed(view: dict, in_reply_to: Optional[str]) -> HTMLResponse:
        def continued() -> bool:
            return place != "ancestor" and in_reply_to in {part["id"] for part in view["focus"]["parts"]}

        return HTMLResponse(rendered(node=view["focus"],
                                     continued=continued(),
                                     selected=selected,
                                     **(await page_context(request, session))),
                            headers={"Profed-Arrived": "part" if continued() else "unit"})

    async def answered(found: Optional[list]) -> HTMLResponse:
        return (await placed(await centered(found[0]["id"], 1, session["token"]), found[0].get("in_reply_to_id"))
                if found else
                HTMLResponse(rendered(holder=holder,
                                      delay=patience(),
                                      address=(f"/arrival?uri={quote(uri, safe='')}&holder={holder}&place={place}"
                                               f"&listed={int(listed)}&selected={selected}&attempt={attempt + 1}"))))

    return await answered((await fetched(f"/api/v2/search?q={quote(uri, safe='')}&type=statuses",
                                         session["token"])).get("statuses"))


@router.delete("/statuses/{status_id}", response_class=HTMLResponse)
@requires_login
async def delete_status(request: Request, session, status_id: str):
    def deleted(response) -> HTMLResponse:
        return HTMLResponse("")

    return deleted(checked(await api_client().request("DELETE",
                                                      f"/api/v1/statuses/{status_id}",
                                                      token=session["token"]),
                           "deleting a status",
                           "deleting failed"))


async def status_action(status_id: str, action: str, token: str, template: str) -> HTMLResponse:
    return HTMLResponse(environment().get_template(template)
                        .render(status=checked(await api_client().post(f"/api/v1/statuses/{status_id}/{action}",
                                                                       token=token),
                                               action,
                                               f"{action} failed").json()))


@router.post("/statuses/{status_id}/reblog", response_class=HTMLResponse)
@requires_login
async def reblog(request: Request, session, status_id: str):
    return await status_action(status_id, "reblog", session["token"], "boost_button.html")


@router.post("/statuses/{status_id}/unreblog", response_class=HTMLResponse)
@requires_login
async def unreblog(request: Request, session, status_id: str):
    return await status_action(status_id, "unreblog", session["token"], "boost_button.html")


@router.post("/statuses/{status_id}/bookmark", response_class=HTMLResponse)
@requires_login
async def bookmark(request: Request, session, status_id: str):
    return await status_action(status_id, "bookmark", session["token"], "bookmark_button.html")


@router.post("/statuses/{status_id}/unbookmark", response_class=HTMLResponse)
@requires_login
async def unbookmark(request: Request, session, status_id: str):
    return await status_action(status_id, "unbookmark", session["token"], "bookmark_button.html")


@cache
def emoji_grid(tone: str) -> str:
    return environment().get_template("emoji_grid.html").render(choices=grid(tone), tone=tone)


@cache
def emoji_grid_etag(tone: str) -> str:
    return f'"{sha256(emoji_grid(tone).encode()).hexdigest()[:32]}"'


def emoji_grid_response(request: Request, tone: str) -> Response:
    def unknown() -> NoReturn:
        raise HTTPException(status_code=404, detail="unknown_skin_tone")

    def headers() -> dict:
        return {"Cache-Control": "public, max-age=86400", "ETag": emoji_grid_etag(tone)}

    return (unknown() if tone and tone not in tones() else
            Response(status_code=304, headers=headers())
            if emoji_grid_etag(tone) in request.headers.get("if-none-match", "") else
            Response(content=emoji_grid(tone), media_type="text/html; charset=utf-8", headers=headers()))


@router.api_route("/emoji/choices", methods=["GET", "HEAD"], response_class=HTMLResponse)
async def emoji_choices(request: Request):
    return emoji_grid_response(request, "")


@router.api_route("/emoji/choices/{tone}", methods=["GET", "HEAD"], response_class=HTMLResponse)
async def emoji_choices_toned(request: Request, tone: str):
    return emoji_grid_response(request, tone)


@router.get("/emoji/picker", response_class=HTMLResponse)
async def emoji_picker(request: Request):
    def picker(session: dict) -> HTMLResponse:
        return HTMLResponse(environment().get_template("picker.html")
                            .render(quick=quick_access(session.get("reactions", {}),
                                                       config().get("client", {}).get("quick_reactions", [])),
                                    tone=session.get("tone", "")),
                            headers={"Cache-Control": "no-store"})

    return picker(await current_user_optional(request) or {})


async def reaction_action(status_id: str, method: str, emoji: str, token: str) -> HTMLResponse:
    return HTMLResponse(environment().get_template("reaction_button.html")
                        .render(status=checked(await api_client().request(method,
                                                                          f"/api/v1/pleroma/statuses/{status_id}"
                                                                          f"/reactions/{quote(emoji)}",
                                                                          token=token),
                                               "reaction",
                                               "reaction failed").json()))


@router.post("/statuses/{status_id}/react", response_class=HTMLResponse)
@requires_login
async def react(request: Request,
                session,
                status_id: str,
                emoji: Annotated[str, Form()],
                previous: Annotated[str, Form()] = ""):
    button = await reaction_action(status_id, "PUT", emoji, session["token"])
    await save_session(request, {**session, **after_react(session, emoji, previous)})

    return button


@router.post("/statuses/{status_id}/unreact/{emoji}", response_class=HTMLResponse)
@requires_login
async def unreact(request: Request, session, status_id: str, emoji: str):
    button = await reaction_action(status_id, "DELETE", emoji, session["token"])
    await save_session(request, {**session, **after_unreact(session, emoji)})

    return button

