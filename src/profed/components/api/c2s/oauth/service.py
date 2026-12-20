# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import secrets
import time
from typing import Optional
from urllib.parse import urlencode

from profed.core.message_bus import message_bus
from profed.http.client import HttpClient

from .provider import configuration


def code_ttl() -> int:
    return 600


def acting_as(**details: Optional[str]) -> dict:
    return {key: value for key, value in details.items() if value is not None}


async def authorization_url(issuer: str,
                            client_id: str,
                            callback_url: str,
                            state: str,
                            scope: str = "openid profile email") -> str:
    oidc_config = await configuration(issuer)
    params = urlencode({"client_id": client_id,
                        "redirect_uri": callback_url,
                        "response_type": "code",
                        "scope": scope,
                        "state": state})

    return f"{oidc_config['authorization_endpoint']}?{params}"


async def exchange_code(issuer: str, nc_client_id: str, nc_client_secret: str, callback_url: str, code: str) -> dict:
    oidc_config = await configuration(issuer)

    return (await HttpClient().post(oidc_config["token_endpoint"],
                                    data={"grant_type":    "authorization_code",
                                          "code":           code,
                                          "redirect_uri":   callback_url,
                                          "client_id":      nc_client_id,
                                          "client_secret":  nc_client_secret})).json()


async def issue_code(client_id: str, username: str, id_token: str, organization: Optional[str] = None) -> str:
    code = secrets.token_urlsafe(32)

    async with message_bus().topic("oauth_codes").publish() as publish:
        await publish(event_type="issued",
                      object_id=code,
                      payload={"client_id": client_id,
                               "username": username,
                               "id_token": id_token,
                               "expires_at": time.time() + code_ttl(),
                               **acting_as(organization=organization)})
    return code


async def consume_code(code: str) -> None:
    async with message_bus().topic("oauth_codes").publish() as publish:
        await publish(event_type="consumed", object_id=code, payload={})


async def issue_token(client_id: str,
                      username: str,
                      organization: Optional[str] = None,
                      via: Optional[str] = None) -> tuple[str, dict]:
    token = secrets.token_urlsafe(32)
    entry = {"username": username, "client_id": client_id, **acting_as(organization=organization, via=via)}

    async with message_bus().topic("oauth_tokens").publish() as publish:
        await publish(event_type="issued", object_id=token, payload=entry)

    return token, entry


async def revoke_token(token: str) -> None:
    async with message_bus().topic("oauth_tokens").publish() as publish:
        await publish(event_type="revoked", object_id=token, payload={})

