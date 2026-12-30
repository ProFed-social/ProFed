# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from typing import Annotated, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile

from profed.components.api.c2s.shared.auth import claimed_username, current_user, recorded_person
from profed.components.api.c2s.shared.media import storage
from profed.components.api.c2s.shared.media.files import owner_of, publish_deleted
from profed.components.api.c2s.shared.media.upload import process_upload
from profed.components.api.http import not_found_if_none


router = APIRouter()
active = False


def init(config: dict) -> None:
    global active
    active = True


@router.post("/media")
async def upload_media(claims: Annotated[dict, Depends(current_user)],
                       file: UploadFile = File(...),
                       description: Optional[str] = Form(default=None),
                       profed_keep_private: bool = Form(default=False)):
    return await process_upload(claimed_username(claims),
                                file,
                                description,
                                **recorded_person(claims),
                                keep_private=profed_keep_private)


@router.delete("/media/{media_id}")
async def delete_media(media_id: str, claims: Annotated[dict, Depends(current_user)]):
    async def deleted(file: dict) -> dict:
        if not file["free"]:
            raise HTTPException(status_code=422, detail="media_in_use")

        await publish_deleted([media_id], claims)

        return {}

    return await deleted(not_found_if_none(await (await storage.storage()).file(await owner_of(claims), media_id),
                                           "media_not_found"))

