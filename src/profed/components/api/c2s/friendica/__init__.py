# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from typing import List

from fastapi import APIRouter

from profed.components.api.active_routers import get_active
from profed.components.api.http import MastodonJSONResponse

from .photos import router as photos


def routers() -> dict:
    return {"photos": photos}


async def init(config: dict, deactivate: List[str]) -> None:
    for active in get_active(routers(), deactivate):
        await active.init(config)


def mount_routers(parent, deactivate: List[str]) -> None:
    router = APIRouter(prefix="/friendica", default_response_class=MastodonJSONResponse)
    for active in get_active(routers(), deactivate):
        router.include_router(active.router)
    parent.include_router(router)

