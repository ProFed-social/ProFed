# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import logging

from fastapi import APIRouter, HTTPException, Path, Request, Response

from profed.components.api.config import cfg
from profed.components.api.s2s.inbox.service import accept_inbox_activity, verified_signer
from profed.http.documents import document_in


logger = logging.getLogger(__name__)
router = APIRouter()


def size_limit() -> int:
    return int(cfg.get("inbox_size_limit", 1024 * 1024))


async def body_of(request: Request) -> bytes:
    body = bytearray()

    async for chunk in request.stream():
        body += chunk
        if len(body) > size_limit():
            raise HTTPException(status_code=413)

    return bytes(body)


async def signed_activity(request: Request) -> tuple[dict, str]:
    body = await body_of(request)
    signer = await verified_signer(request.method, request.url.path, dict(request.headers), body)
    if signer is None:
        raise HTTPException(status_code=401)

    activity = document_in(body)
    if not isinstance(activity, dict):
        raise ValueError("the activity is not an object")

    return activity, signer


@router.post("/actors/{username}/inbox")
async def inbox(request: Request, username: str = Path(pattern=r"^[a-zA-Z0-9_.-]+$")):
    try:
        activity, signer = await signed_activity(request)
        if not await accept_inbox_activity(username, activity, signer):
            raise HTTPException(status_code=404)

        return Response(status_code=202)

    except ValueError:
        raise HTTPException(status_code=400)


@router.post("/actor/inbox")
async def instance_inbox(request: Request):
    try:
        activity, _ = await signed_activity(request)
        logger.info("instance inbox: discarding %s from %s", activity.get("type"), activity.get("actor"))

        return Response(status_code=202)

    except ValueError:
        raise HTTPException(status_code=400)

