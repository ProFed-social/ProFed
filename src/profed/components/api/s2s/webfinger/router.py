# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from typing import NoReturn, Optional

from fastapi import APIRouter, HTTPException, Query

from .service import resolve_acct_from_actor_url, resolve_actor_url


router = APIRouter()


@router.api_route("/.well-known/webfinger", methods=["GET", "HEAD"])
async def webfinger(resource: str = Query(pattern=r"^(acct:[^@]+@[^@]+|https?://.+)$")) -> dict:
    def unknown() -> NoReturn:
        raise HTTPException(status_code=404)

    async def addressed() -> Optional[str]:
        return (await resolve_actor_url(resource.removeprefix("acct:"))
                if resource.startswith("acct:") else
                resource)

    async def current(actor_url: Optional[str]) -> str:
        return (await resolve_acct_from_actor_url(actor_url) if actor_url is not None else None) or unknown()

    acct = await current(await addressed())

    return {"subject": f"acct:{acct}",
            "links": [{"rel": "self", "type": "application/activity+json", "href": await resolve_actor_url(acct)}]}

