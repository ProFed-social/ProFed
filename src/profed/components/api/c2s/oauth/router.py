# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import logging
import secrets
from typing import NoReturn
from urllib.parse import urlencode

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import RedirectResponse

from profed.components.api.c2s.shared.organizations.acting import acting, identities
from profed.components.api.c2s.shared.organizations.offered import offered
from profed.core.key_value_store import key_value_store
from profed.handles import is_marked_as_organization

from .choice import choice_key, choice_page
from .projection import get_app, get_code, get_token, register_token
from .provider import claims_of
from .service import authorization_url, consume_code, exchange_code, issue_code, issue_token, revoke_token


logger = logging.getLogger(__name__)
router = APIRouter()


def state_ttl() -> int:
    return 600


def held():
    configuration: dict = {}

    def init(config: dict) -> None:
        configuration["config"] = config

    def setting(name: str):
        return configuration["config"][name]

    return init, setting


init, setting = held()


def state_key(state: str) -> str:
    return f"api:oauth:state:{state}"


def refused(status: int, detail: str) -> NoReturn:
    raise HTTPException(status_code=status, detail=detail)


def registered(client_id: str) -> dict:
    app = get_app(client_id)
    return app if app is not None else refused(401, "invalid_client")


def username_of(claims: dict) -> str:
    username = claims.get("preferred_username") or claims.get("sub")
    return (refused(502, "invalid_token") if not isinstance(username, str) else
            refused(403, "reserved_username") if is_marked_as_organization(username) else
            username)


def text(form, name: str) -> str:
    value = form.get(name)
    return value if isinstance(value, str) else ""


def completed(pending: dict, code: str, status_code: int) -> RedirectResponse:
    return RedirectResponse(f"{pending['redirect_uri']}?{urlencode({'code': code, 'state': pending['state']})}",
                            status_code=status_code)


def chosen(pending: dict | None) -> dict:
    return pending if pending is not None else refused(404, "unknown_choice")


async def handed_on(pending: dict, username: str, id_token: str) -> RedirectResponse:
    async def chooser() -> RedirectResponse:
        choice = secrets.token_urlsafe(16)
        await key_value_store().set(choice_key(choice),
                                    {**pending, "username": username, "id_token": id_token},
                                    state_ttl())
        return RedirectResponse(f"{choice_page()}?{urlencode({'choice': choice})}")

    return (await chooser()
            if pending.get("identity") != "person" and await identities(username) else
            completed(pending, await issue_code(pending["client_id"], username, id_token), 307))


@router.get("/oauth/authorize")
async def authorize(response_type: str = Query(),
                    client_id: str = Query(),
                    redirect_uri: str = Query(),
                    scope: str = Query(default="read"),
                    state: str = Query(default=""),
                    profed_identity: str = Query(default="")):
    async def provider_location(nc_state: str) -> str:
        try:
            return await authorization_url(issuer=setting("oidc_issuer"),
                                           client_id=setting("oidc_client_id"),
                                           callback_url=setting("oidc_callback_url"),
                                           state=nc_state)
        except Exception:
            logger.warning("reaching the identity provider failed", exc_info=True)
            refused(503, "identity_provider_unavailable")

    async def redirected(nc_state: str, location: str) -> RedirectResponse:
        await key_value_store().set(state_key(nc_state),
                                    {"client_id": client_id,
                                     "redirect_uri": redirect_uri,
                                     "state": state,
                                     "identity": profed_identity},
                                    state_ttl())
        return RedirectResponse(location)

    async def started(app: dict) -> RedirectResponse:
        nc_state = secrets.token_urlsafe(16)
        return (await redirected(nc_state, await provider_location(nc_state))
                if redirect_uri in app["redirect_uris"].split() else
                refused(400, "invalid_redirect_uri"))

    return (await started(registered(client_id))
            if response_type == "code" else
            refused(400, "unsupported_response_type"))


@router.get("/oauth/callback")
async def callback(code: str = Query(), state: str = Query()):
    def found(pending: dict | None) -> dict:
        return pending if pending is not None else refused(400, "invalid_state")

    async def tokens_for() -> dict:
        try:
            return await exchange_code(issuer=setting("oidc_issuer"),
                                       nc_client_id=setting("oidc_client_id"),
                                       nc_client_secret=setting("oidc_client_secret"),
                                       callback_url=setting("oidc_callback_url"),
                                       code=code)
        except Exception:
            refused(502, "upstream_error")

    def present(id_token: str | None) -> str:
        return id_token if id_token else refused(502, "no_id_token")

    async def verified(id_token: str) -> dict:
        claims = await claims_of(setting("oidc_issuer"), setting("oidc_client_id"), id_token)
        return claims if claims is not None else refused(502, "invalid_token")

    pending = found(await key_value_store().get(state_key(state)))
    await key_value_store().delete(state_key(state))
    id_token = present((await tokens_for()).get("id_token"))
    return await handed_on(pending, username_of(await verified(id_token)), id_token)


@router.get("/oauth/choices/{choice}")
async def choices(choice: str) -> dict:
    pending = chosen(await key_value_store().get(choice_key(choice)))
    return {"application": registered(pending["client_id"])["client_name"],
            "identities": await offered(pending["username"])}


@router.post("/oauth/choose")
async def choose(request: Request):
    form = await request.form()
    pending = chosen(await key_value_store().get(choice_key(text(form, "choice"))))

    def permitted(row: dict | None) -> str:
        return row["id"] if row is not None else refused(403, "not_permitted")

    async def organization(identity: str) -> str | None:
        return None if identity == "person" else permitted(await acting(pending["username"], identity))

    await key_value_store().delete(choice_key(text(form, "choice")))
    return completed(pending,
                     await issue_code(pending["client_id"],
                                      pending["username"],
                                      pending["id_token"],
                                      await organization(text(form, "identity"))),
                     303)


@router.post("/oauth/token")
async def token(request: Request):
    form = await request.form()

    def application() -> dict:
        app = get_app(text(form, "client_id"))
        return (app
                if app is not None and app["client_secret"] == text(form, "client_secret") else
                refused(401, "invalid_client"))

    def grant() -> dict:
        entry = get_code(text(form, "code"))
        return (entry
                if entry is not None and entry["client_id"] == text(form, "client_id") else
                refused(400, "invalid_grant"))

    async def issued(app: dict, entry: dict) -> dict:
        await consume_code(text(form, "code"))
        access_token, issued_entry = await issue_token(text(form, "client_id"),
                                                       entry["username"],
                                                       entry.get("organization"))
        register_token(access_token, issued_entry)
        return {"access_token": access_token, "token_type": "Bearer", "scope": app["scopes"]}

    def granted() -> tuple[dict, dict]:
        return ((application(), grant())
                if text(form, "grant_type") == "authorization_code" else
                refused(400, "unsupported_grant_type"))

    return await issued(*granted())


@router.post("/oauth/revoke")
async def revoke(request: Request):
    form = await request.form()
    revoked = text(form, "token")

    if revoked and get_token(revoked) is not None:
        await revoke_token(revoked)

    return {}

