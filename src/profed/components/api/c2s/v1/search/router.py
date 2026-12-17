# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from typing import Annotated, Optional

from fastapi import APIRouter, Depends, Query

from profed.components.api.c2s.shared.auth import current_user
from profed.components.api.c2s.shared.search.resolvers import resolve_search
from profed.identity import actor_url_from_username

router = APIRouter()
active = False


def init(config: dict) -> None:
    global active
    active = True


@router.get("/search")
async def search(q: str,
                 claims: Annotated[dict, Depends(current_user)],
                 t: Annotated[Optional[str], Query(alias="type")] = None,
                 resolve: bool = False,
                 limit: int = 20):
    return await resolve_search(q,
                                t=t,
                                resolve=resolve,
                                limit=limit,
                                viewer=actor_url_from_username(claims.get("preferred_username") or claims["sub"]))

