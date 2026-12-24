# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from typing import Annotated, Optional

from fastapi import APIRouter, Depends, HTTPException, Query

from profed.components.api.c2s.shared.auth import current_user, current_user_optional
from profed.components.api.c2s.shared.pagination import paginated
from profed.components.api.c2s.shared.statuses import service, user_timeline
from profed.identity import actor_url_from_username


router = APIRouter()
active = False


def init(config: dict) -> None:
    global active
    active = True


@router.get("/timelines/home")
@paginated()
async def home_timeline(claims: Annotated[dict, Depends(current_user)],
                        limit: int = Query(default=20, ge=1, le=40),
                        max_id: Optional[str] = Query(default=None),
                        since_id: Optional[str] = Query(default=None)):
    username = claims.get("preferred_username") or claims.get("sub")
    viewer = actor_url_from_username(username)

    return await service.make_statuses(await (await user_timeline.storage()).fetch(username,
                                                                                   viewer,
                                                                                   limit=limit,
                                                                                   max_id=max_id,
                                                                                   since_id=since_id),
                                       viewer)


@router.get("/timelines/public")
async def public_timeline(claims: Annotated[dict | None, Depends(current_user_optional)],
                          limit: int = Query(default=20, ge=1, le=40),
                          max_id: Optional[str] = Query(default=None),
                          since_id: Optional[str] = Query(default=None),
                          local: bool = Query(default=False)):
    return []


@router.get("/timelines/tag/{hashtag}")
async def hashtag_timeline(hashtag: str,
                           claims: Annotated[dict | None, Depends(current_user_optional)],
                           limit: int = Query(default=20, ge=1, le=40),
                           max_id: Optional[str] = Query(default=None),
                           since_id: Optional[str] = Query(default=None),
                           local: bool = Query(default=False)):
    return []


@router.get("/timelines/list/{list_id}")
async def list_timeline(list_id: str,
                        claims: Annotated[dict, Depends(current_user)],
                        limit: int = Query(default=20, ge=1, le=40),
                        max_id: Optional[str] = Query(default=None),
                        since_id: Optional[str] = Query(default=None)):
    raise HTTPException(status_code=404, detail="list_not_found")

