# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from typing import Optional

from profed.components.api.s2s.actor.storage import storage
from profed.identity import profile_url_from_username
from profed.models.activity_pub import Actor, Organization, Person


def model_of(payload: dict) -> type[Actor]:
    return Organization if payload.get("type") == "Organization" else Person


async def resolve_actor(username: str) -> Optional[Actor]:
    def described(payload: dict) -> Actor:
        return model_of(payload).model_validate({**payload,
                                                 "url": payload.get("url") or profile_url_from_username(username)})

    payload = await (await storage()).fetch(username)
    return described(payload) if payload is not None else None

