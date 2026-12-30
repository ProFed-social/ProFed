# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from typing import List

from fastapi import APIRouter

from profed.components.api.active_routers import get_active
from profed.components.api.http import MastodonJSONResponse

from .media import router as media
from .organizations import router as organizations
from .reactions import router as reactions
from .timeline import router as timeline


def routers() -> dict:
    return {"timeline": timeline, "reactions": reactions, "organizations": organizations, "media": media}


async def init(config: dict, deactivate: List[str]) -> None:
    for active in get_active(routers(), deactivate):
        await active.init(config)


def mount_routers(parent, deactivate: List[str]) -> None:
    router = APIRouter(prefix="/profed", default_response_class=MastodonJSONResponse)
    for active in get_active(routers(), deactivate):
        router.include_router(active.router)
    parent.include_router(router)

