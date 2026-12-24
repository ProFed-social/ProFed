# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from typing import Any, Optional

from .attribution import origin


def published_key(actor: dict) -> dict:
    def described(key: Any) -> dict:
        return key if isinstance(key, dict) else {}

    return described(actor.get("publicKey"))


def public_key_pem(actor: dict) -> Optional[str]:
    def text(pem: Any) -> Optional[str]:
        return pem if isinstance(pem, str) and pem else None

    return text(published_key(actor).get("publicKeyPem"))


def key_address(actor_url: str, actor: dict) -> str:
    def own(key_id: Any) -> str:
        return key_id.split("#")[0] if isinstance(key_id, str) and origin(key_id) == origin(actor_url) else actor_url

    return own(published_key(actor).get("id"))

