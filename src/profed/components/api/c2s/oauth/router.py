# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import logging
import secrets
from urllib.parse import urlencode
from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import RedirectResponse
from profed.core.key_value_store import key_value_store
from .projection import get_app, get_code, get_token, register_token
from .service import authorization_url, exchange_code, issue_code, consume_code, issue_token, revoke_token
from .provider import claims_of


logger = logging.getLogger(__name__)
router = APIRouter()

STATE_TTL = 600

_config: dict = {}


def init(config: dict) -> None:
    global _config
    _config = config


def state_key(state: str) -> str:
    return f"api:oauth:state:{state}"


@router.get("/oauth/authorize")
async def authorize(response_type: str = Query(),
                    client_id: str = Query(),
                    redirect_uri: str = Query(),
                    scope: str = Query(default="read"),
                    state: str = Query(default="")):
    if response_type != "code":
        raise HTTPException(status_code=400, detail="unsupported_response_type")

    app = get_app(client_id)
    if app is None:
        raise HTTPException(status_code=401, detail="invalid_client")

    if redirect_uri not in app["redirect_uris"].split():
        raise HTTPException(status_code=400, detail="invalid_redirect_uri")

    nc_state = secrets.token_urlsafe(16)

    try:
        location = await authorization_url(issuer=_config["oidc_issuer"],
                                           client_id=_config["oidc_client_id"],
                                           callback_url=_config["oidc_callback_url"],
                                           state=nc_state)
    except Exception:
        logger.warning("reaching the identity provider failed", exc_info=True)
        raise HTTPException(status_code=503, detail="identity_provider_unavailable")

    await key_value_store().set(state_key(nc_state),
                                {"client_id": client_id, "redirect_uri": redirect_uri, "state": state},
                                STATE_TTL)
    return RedirectResponse(location)


@router.get("/oauth/callback")
async def callback(code: str = Query(), state: str = Query()):
    pending = await key_value_store().get(state_key(state))
    if pending is None:
        raise HTTPException(status_code=400, detail="invalid_state")

    await key_value_store().delete(state_key(state))
    client_id, redirect_uri, original_state = pending["client_id"], pending["redirect_uri"], pending["state"]
    try:
        tokens = await exchange_code(issuer=_config["oidc_issuer"],
                                     nc_client_id=_config["oidc_client_id"],
                                     nc_client_secret=_config["oidc_client_secret"],
                                     callback_url=_config["oidc_callback_url"],
                                     code=code)
    except Exception:
        raise HTTPException(status_code=502, detail="upstream_error")

    id_token = tokens.get("id_token")
    if not id_token:
        raise HTTPException(status_code=502, detail="no_id_token")

    claims = await claims_of(_config["oidc_issuer"], _config["oidc_client_id"], id_token)
    if claims is None:
        raise HTTPException(status_code=502, detail="invalid_token")

    username = claims.get("preferred_username") or claims.get("sub")
    profed_code = await issue_code(client_id, username, id_token)

    params = urlencode({"code": profed_code, "state": original_state})
    return RedirectResponse(f"{redirect_uri}?{params}")


@router.post("/oauth/token")
async def token(request: Request):
    form = await request.form()
    grant_type = form.get("grant_type")
    code = form.get("code")
    client_id = form.get("client_id")
    client_secret = form.get("client_secret")

    if grant_type != "authorization_code":
        raise HTTPException(status_code=400, detail="unsupported_grant_type")

    app = get_app(client_id)
    if app is None or app["client_secret"] != client_secret:
        raise HTTPException(status_code=401, detail="invalid_client")

    entry = get_code(code)
    if entry is None or entry["client_id"] != client_id:
        raise HTTPException(status_code=400, detail="invalid_grant")

    await consume_code(code)
    access_token = await issue_token(client_id, entry["username"])
    register_token(access_token, entry["username"], client_id)

    return {"access_token": access_token, "token_type": "Bearer", "scope": app["scopes"]}


@router.post("/oauth/revoke")
async def revoke(request: Request):
    form = await request.form()
    token = form.get("token")

    if token and get_token(token) is not None:
        await revoke_token(token)

    return {}

