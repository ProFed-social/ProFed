# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from typing import Annotated, Optional

from fastapi import APIRouter, Depends, File, Form, UploadFile

from profed.components.api.c2s.shared.auth import claimed_username, current_user, recorded_person
from profed.components.api.c2s.shared.media.upload import process_upload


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

