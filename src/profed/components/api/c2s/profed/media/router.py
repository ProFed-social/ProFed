# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime
from typing import Annotated, NoReturn, Optional

from fastapi import APIRouter, Depends, HTTPException, Query

from profed.components.api.c2s.shared.auth import current_user
from profed.components.api.c2s.shared.media import storage
from profed.components.api.c2s.shared.media.files import owner_of, publish_deleted
from profed.components.api.c2s.shared.media.upload import mastodon_type
from profed.components.api.c2s.shared.pagination import cursor_in, only, paginated
from profed.components.api.c2s.shared.statuses.position import date_of
from profed.core.media_storage import media_storage
from profed.models import MediaKind


router = APIRouter()


async def init(config: dict) -> None:
    return None


def preview_of(file: dict) -> Optional[str]:
    kind = MediaKind.of(file["content_type"])
    scaled = next((variant
                   for variant in ("preview", "large", "wide", "icon", "small")
                   if variant in file["variants"]),
                  "small" if kind is MediaKind.video and file["width"] else None)

    return (media_storage().url_for(file["file_id"], scaled)
            if scaled is not None else
            file["url"]
            if kind is MediaKind.image else
            None)


def shown(file: dict) -> dict:
    return {"id": file["file_id"],
            "type": mastodon_type(file["content_type"]),
            "url": file["url"],
            "preview_url": preview_of(file),
            "mime_type": file["content_type"],
            "filename": file["filename"],
            "description": file["description"],
            "meta": ({"original": {"width": file["width"], "height": file["height"]}}
                     if file["width"] or file["height"] else
                     None),
            "size": file["size"],
            "created_at": date_of(file["uploaded_at"]),
            "posts": file["posts"],
            "in_profile": file["in_profile"],
            "unused": file["unused"]}


def written(place: storage.Place) -> str:
    return f"{place.uploaded_at.isoformat()}_{place.file_id}"


def refused() -> NoReturn:
    raise HTTPException(status_code=422, detail="max_id is not a cursor of this list")


def read(cursor: Optional[str]) -> Optional[storage.Place]:
    def place(moment: str, file_id: str) -> storage.Place:
        try:
            return storage.Place(datetime.fromisoformat(moment), file_id)
        except ValueError:
            refused()

    return place(*cursor.split("_")) if cursor and cursor.count("_") == 1 else refused() if cursor else None


@router.get("/media")
@paginated(convert=only("file"), cursor=cursor_in("cursor"))
async def files(claims: Annotated[dict, Depends(current_user)],
                *,
                unused: bool = False,
                limit: int = Query(default=40, ge=1, le=80),
                max_id: Optional[str] = None):
    media = await storage.storage()

    return [{"file": shown(file), "cursor": written(storage.Place(file["uploaded_at"], file["file_id"]))}
            for file in await (media.unused_files if unused else media.files)(await owner_of(claims),
                                                                              read(max_id),
                                                                              limit)]


@router.get("/media/totals")
async def totals(claims: Annotated[dict, Depends(current_user)]):
    return await (await storage.storage()).totals(await owner_of(claims))


@router.delete("/media/unused")
async def delete_unused(claims: Annotated[dict, Depends(current_user)]):
    unused = await (await storage.storage()).all_unused(await owner_of(claims))
    await publish_deleted([file["file_id"] for file in unused], claims)

    return {"files": len(unused), "size": sum(file["size"] for file in unused)}

