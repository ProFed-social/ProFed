# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from functools import wraps
import inspect
import logging
import secrets
import time
from typing import NoReturn
from urllib.parse import urlencode

from fastapi import APIRouter, Request
from fastapi.responses import RedirectResponse, Response

from profed.core.config import config
from profed.core.key_value_store import key_value_store
from profed.identity import domain

from .api_client import api_client
from .errors import ClientError, ClientRoute
from .pictures import after_scaling, is_scaling
from .reactions import from_history


logger = logging.getLogger(__name__)
router = APIRouter(route_class=ClientRoute)

SESSION_COOKIE = "session"
STATE_COOKIE = "oauth_state"
RETURN_COOKIE = "oauth_return"
DEFAULT_SCOPE = "read write"
DEFAULT_SESSION_TTL = 86400
STATE_TTL = 600


def session_key(sid: str) -> str:
    return f"client:session:{sid}"


def editor_path() -> str:
    return "/profile/edit"


def safe_next(target: str | None) -> str:
    return (target
            if (target and
                target.startswith("/") and
                not target.startswith(("//", "/\\")) and
                target.split("?", 1)[0] != "/login") else
            "/")


def login_url(request) -> str:
    def full_path() -> str:
        return request.url.path + (f"?{request.url.query}" if request.url.query else "")
    return "/login?" + urlencode({"next": safe_next(full_path())})


async def current_user_optional(request: Request):
    sid = request.cookies.get(SESSION_COOKIE)
    return None if sid is None else await key_value_store().get(session_key(sid))


def posting_defaults(source: dict) -> dict:
    return {"visibility": source.get("privacy") or "public", "language": source.get("language") or ""}


def known_as(session: dict, username: str, acct: str) -> dict:
    return {**session,
            "username": username,
            "acct": acct,
            "display_name": (username
                             if session.get("display_name") in (None, session["username"]) else
                             session["display_name"]),
            "checked": time.time()}


def is_outdated(session: dict) -> bool:
    return bool(session.get("acting")) and time.time() - session.get("checked", 0) > 60


async def with_current_account(request: Request, session: dict) -> dict:
    def named(following: dict, account: dict) -> dict:
        return known_as(following, account["username"], account["acct"]) if is_outdated(session) else following

    def faced(account: dict) -> dict:
        return after_scaling(session, account.get("avatar")) if is_scaling(session) else session

    async def saved(following: dict) -> dict:
        if following is not session:
            await save_session(request, following)
        return following

    async def looked_up(response) -> dict:
        return (await saved(named(faced(response.json()), response.json())) if response.status_code == 200 else session)

    return (await looked_up(await api_client().get("/api/v1/accounts/verify_credentials", token=session["token"]))
            if is_scaling(session) or is_outdated(session) else
            session)


async def page_context(request, session=None):
    def context(known: dict) -> dict:
        return {"current_username": known.get("username"),
                "current_acct": known.get("acct"),
                "current_display_name": known.get("display_name") or known.get("username"),
                "current_avatar": known.get("avatar"),
                "acting": known.get("acting"),
                "signed_in": bool(known),
                "profile_pending": bool(known.get("profile_pending")),
                "posting": known.get("posting") or posting_defaults({}),
                "login_url": login_url(request)}
    return context(await with_current_account(request,
                                              (session
                                               if session is not None else
                                               await current_user_optional(request)) or {}))


def redirected(request: Request, target: str, status: int) -> Response:
    return (RedirectResponse(target, status_code=303)
            if request.method == "GET" else
            Response(status_code=status, headers={"HX-Redirect": target}))


def guarded(f, admits_pending: bool):
    @wraps(f)
    async def route(*args, **kwargs):
        async def answered(session):
            return (redirected(kwargs["request"], login_url(kwargs["request"]), 401)
                    if session is None else
                    redirected(kwargs["request"], editor_path(), 403)
                    if session.get("profile_pending") and not admits_pending else
                    await f(*args, **{**kwargs, "session": session}))
        return await answered(await current_user_optional(kwargs["request"]))

    def signature() -> inspect.Signature:
        return inspect.signature(f).replace(parameters=[parameter
                                                        for name, parameter in inspect.signature(f).parameters.items()
                                                        if name != "session"])
    setattr(route, "__signature__", signature())
    return route


def requires_login(f):
    return guarded(f, admits_pending=False)


def requires_session(f):
    return guarded(f, admits_pending=True)


@router.get("/login")
async def login(request: Request):
    cfg = config().get("client", {})
    state = secrets.token_urlsafe(16)
    target = safe_next(request.query_params.get("next"))
    response = RedirectResponse("/oauth/authorize?" + urlencode({"response_type": "code",
                                                                 "client_id": cfg["client_id"],
                                                                 "redirect_uri": f"https://{domain()}/auth/callback",
                                                                 "scope": cfg["scope"],
                                                                 "state": state,
                                                                 "profed_identity": "person"}),
                                status_code=302)
    response.set_cookie(STATE_COOKIE,
                        state,
                        max_age=STATE_TTL,
                        httponly=True,
                        secure=cfg["cookie_secure"],
                        samesite="lax")
    if target != "/":
        response.set_cookie(RETURN_COOKIE,
                            target,
                            max_age=STATE_TTL,
                            httponly=True,
                            secure=cfg["cookie_secure"],
                            samesite="lax")
    return response


async def access_token(code: str, client_id: str, client_secret: str) -> str:
    def failed(response) -> NoReturn:
        logger.warning("token exchange failed: %s %s", response.status_code, response.text)
        raise ClientError(502,
                          "Sign-in failed",
                          "The server could not complete the sign-in. This is often temporary, so signing in again "
                          "usually works. If it keeps happening, please let the administrator of this instance know.",
                          "/login")

    def exchanged(response) -> str:
        return response.json()["access_token"] if response.status_code == 200 else failed(response)
    return exchanged(await api_client().post("/oauth/token",
                                             data={"grant_type": "authorization_code",
                                                   "code": code,
                                                   "client_id": client_id,
                                                   "client_secret": client_secret}))


async def signed_in_account(token: str) -> dict | None:
    def known(response) -> dict | None:
        return None if response.status_code == 404 else response.raise_for_status().json()
    return known(await api_client().get("/api/v1/accounts/verify_credentials", token=token))


async def reaction_state(token: str) -> dict:
    def failed(response) -> dict:
        logger.warning("fetching the reaction history failed: %s %s", response.status_code, response.text)
        return from_history({})

    def state(response) -> dict:
        return from_history(response.json()) if response.status_code == 200 else failed(response)
    return state(await api_client().get("/api/profed/reactions/history", token=token))


async def opened_session(token: str) -> dict:
    async def session(me: dict | None) -> dict:
        return ({"token": token,
                 "profile_pending": True,
                 "posting": posting_defaults({}),
                 **from_history({})}
                if me is None else
                {"username": me["username"],
                 "acct": me["acct"],
                 "display_name": me.get("display_name") or me["username"],
                 "avatar": me.get("avatar"),
                 "token": token,
                 "posting": posting_defaults(me.get("source") or {}),
                 **await reaction_state(token)})
    return await session(await signed_in_account(token))


async def save_session(request: Request, session):
    sid = request.cookies.get(SESSION_COOKIE)
    if sid is not None:
        await key_value_store().set(session_key(sid), session, config().get("client", {})["session_ttl"])


@router.get("/auth/callback")
async def callback(request: Request, code: str, state: str):
    cfg = config().get("client", {})
    if request.cookies.get(STATE_COOKIE) != state:
        raise ClientError(400,
                          "Sign-in failed",
                          "This sign-in link does not belong to your browser session. That happens when the link is "
                          "old, was opened in another browser, or cookies are blocked for this site.",
                          "/login")
    sid = secrets.token_urlsafe(32)
    session = await opened_session(await access_token(code, cfg["client_id"], cfg["client_secret"]))
    await key_value_store().set(session_key(sid), session, cfg["session_ttl"])
    response = RedirectResponse((editor_path()
                                 if session.get("profile_pending") else
                                 safe_next(request.cookies.get(RETURN_COOKIE))),
                                status_code=303)
    response.set_cookie(SESSION_COOKIE,
                        sid,
                        max_age=cfg["session_ttl"],
                        httponly=True,
                        secure=cfg["cookie_secure"],
                        samesite="lax")
    response.delete_cookie(STATE_COOKIE)
    response.delete_cookie(RETURN_COOKIE)
    return response


def person_of(session: dict) -> dict:
    return session.get("person") or session


async def revoked(token: str) -> None:
    await api_client().post("/oauth/revoke", data={"token": token})


@router.get("/logout")
async def logout(request: Request):
    sid = request.cookies.get(SESSION_COOKIE)
    session = await current_user_optional(request)
    if session is not None:
        await revoked(person_of(session)["token"])
    if sid is not None:
        await key_value_store().delete(session_key(sid))
    response = RedirectResponse("/", status_code=303)
    response.delete_cookie(SESSION_COOKIE)
    return response

