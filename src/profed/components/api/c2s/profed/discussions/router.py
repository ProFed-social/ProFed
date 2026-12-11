# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from fastapi import APIRouter, Depends, HTTPException
from typing import Annotated
from profed.identity import actor_url_from_username
from profed.components.api.c2s.shared.auth import current_user
from profed.components.api.c2s.shared.statuses import as_objects
from profed.components.api.c2s.profed.discussions import service


router = APIRouter()
active = False


def init(config: dict) -> None:
    global active
    active = True


@router.get("/statuses/{id}/discussion")
async def discussion(id: str, claims: Annotated[dict, Depends(current_user)]):
    username = claims.get("preferred_username") or claims.get("sub")

    if not username:
        raise HTTPException(status_code=401, detail="invalid_token")

    viewer = actor_url_from_username(username)
    row = await (await as_objects.storage()).get(id, viewer) if id.isdigit() else None

    if row is None:
        raise HTTPException(status_code=404, detail="status_not_found")

    if not row["visible"]:
        raise HTTPException(status_code=403, detail="status_not_visible")

    nodes = await service.discussion(row["url"], viewer)

    if not nodes:
        raise HTTPException(status_code=404, detail="discussion_not_available")

    return nodes

