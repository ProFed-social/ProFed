# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import time
from typing import Optional

from profed.core.persistence.projections import build_projection
from profed.topics import oauth_apps, oauth_codes, oauth_tokens


def token_registry() -> tuple:
    tokens: dict[str, dict] = {}

    def get_token(token: str) -> Optional[dict]:
        return tokens.get(token)

    def register_token(token: str, entry: dict) -> None:
        tokens[token] = {"token": token, **entry}

    async def forgotten() -> None:
        tokens.clear()

    async def issued(object_id: str, payload: dict) -> None:
        register_token(object_id, payload)

    async def revoked(object_id: str, payload: dict) -> None:
        tokens.pop(object_id, None)

    async def known(item: dict) -> None:
        tokens[item["token"]] = item

    return (get_token,
            register_token,
            *build_projection(topic=oauth_tokens,
                              init=forgotten,
                              on_snapshot_item=known,
                              on_message_type={"issued": issued, "revoked": revoked}))


def app_registry() -> tuple:
    apps: dict[str, dict] = {}

    def get_app(client_id: str) -> Optional[dict]:
        return apps.get(client_id)

    async def forgotten() -> None:
        apps.clear()

    async def created(object_id: str, payload: dict) -> None:
        apps[object_id] = {"client_id": object_id,
                           "client_secret": payload["client_secret"],
                           "client_name": payload["client_name"],
                           "redirect_uris": payload["redirect_uris"],
                           "scopes": payload["scopes"]}

    async def known(item: dict) -> None:
        apps[item["client_id"]] = item

    return (get_app,
            *build_projection(topic=oauth_apps,
                              init=forgotten,
                              on_snapshot_item=known,
                              on_message_type={"created": created}))


def code_registry() -> tuple:
    codes: dict[str, dict] = {}

    def valid(entry: Optional[dict]) -> bool:
        return entry is not None and entry["expires_at"] >= time.time()

    def dropped(code: str) -> None:
        codes.pop(code, None)

    def get_code(code: str) -> Optional[dict]:
        entry = codes.get(code)
        return entry if valid(entry) else dropped(code)

    def kept(code: str, entry: dict) -> None:
        if valid(entry):
            codes[code] = entry

    async def forgotten() -> None:
        codes.clear()

    async def issued(object_id: str, payload: dict) -> None:
        kept(object_id, {"code": object_id, **payload})

    async def consumed(object_id: str, payload: dict) -> None:
        codes.pop(object_id, None)

    async def known(item: dict) -> None:
        kept(item["code"], item)

    def held() -> int:
        return len(codes)

    return (get_code,
            held,
            *build_projection(topic=oauth_codes,
                              init=forgotten,
                              on_snapshot_item=known,
                              on_message_type={"issued": issued, "consumed": consumed}))


get_token, register_token, tokens_handle_events, tokens_rebuild, tokens_reset_last_seen = token_registry()
get_app, apps_handle_events, apps_rebuild, apps_reset_last_seen = app_registry()
get_code, codes_held, codes_handle_events, codes_rebuild, codes_reset_last_seen = code_registry()

