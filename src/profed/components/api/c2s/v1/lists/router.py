# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from fastapi import APIRouter, Depends, HTTPException, Query
from typing import Annotated, Optional
from profed.components.api.c2s.shared.auth import acting_url, current_user
from profed.components.api.c2s.shared.bookmarks import storage as bookmarks
from profed.components.api.c2s.shared.pagination import cursor_in, only, paginated
from profed.components.api.c2s.shared.statuses import as_objects, service


router = APIRouter()


active = False


def init(config: dict) -> None:
    global active
    active = True


@router.get("/lists")
async def get_lists(claims: Annotated[dict, Depends(current_user)]):
    return []


async def _marked_statuses(marks: list, actor_url: str) -> list:
    store = await as_objects.storage()
    rows = {row["url"]: row
            for row in await store.rows_for_urls([mark["object_url"] for mark in marks], actor_url)}
    found = [mark for mark in marks if mark["object_url"] in rows]

    return [{"marked_at": mark["marked_at"], "status": status}
            for mark, status in zip(found,
                                    await service.make_statuses([rows[mark["object_url"]] for mark in found],
                                                                actor_url))]


@router.get("/bookmarks")
@paginated(convert=only("status"), cursor=cursor_in("marked_at"))
async def get_bookmarks(claims: Annotated[dict, Depends(current_user)],
                        limit: int = Query(default=20, ge=1, le=40),
                        max_id: Optional[int] = Query(default=None),
                        since_id: Optional[int] = Query(default=None)):
    actor_url = acting_url(claims)
    marks = await (await bookmarks.storage()).page(actor_url, limit, max_id, since_id)

    return await _marked_statuses(marks, actor_url) if marks else []


@router.get("/favourites")
async def get_favourites(claims: Annotated[dict, Depends(current_user)],
                         limit: int = Query(default=20, ge=1, le=40),
                         max_id: Optional[str] = Query(default=None),
                         since_id: Optional[str] = Query(default=None)):
    return []


@router.get("/filters")
async def get_filters(claims: Annotated[dict, Depends(current_user)]):
    return []


@router.post("/lists")
async def create_list(claims: Annotated[dict, Depends(current_user)]):
    raise HTTPException(status_code=422, detail="lists_not_supported")


@router.get("/lists/{list_id}")
async def get_list(list_id: str, claims: Annotated[dict, Depends(current_user)]):
    raise HTTPException(status_code=404, detail="list_not_found")


@router.put("/lists/{list_id}")
async def update_list(list_id: str, claims: Annotated[dict, Depends(current_user)]):
    raise HTTPException(status_code=404, detail="list_not_found")


@router.delete("/lists/{list_id}")
async def delete_list(list_id: str, claims: Annotated[dict, Depends(current_user)]):
    raise HTTPException(status_code=404, detail="list_not_found")


@router.get("/lists/{list_id}/accounts")
async def get_list_accounts(list_id: str, claims: Annotated[dict, Depends(current_user)]):
    raise HTTPException(status_code=404, detail="list_not_found")


@router.post("/lists/{list_id}/accounts")
async def add_list_accounts(list_id: str, claims: Annotated[dict, Depends(current_user)]):
    raise HTTPException(status_code=404, detail="list_not_found")


@router.delete("/lists/{list_id}/accounts")
async def remove_list_accounts(list_id: str, claims: Annotated[dict, Depends(current_user)]):
    raise HTTPException(status_code=404, detail="list_not_found")

