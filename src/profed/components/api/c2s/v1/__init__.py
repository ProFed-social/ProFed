# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio
from typing import List
from fastapi import APIRouter
from profed.components.api.http import MastodonJSONResponse
from profed.core.media_storage import init_media_storage
from profed.components.api.active_routers import get_active

from .media import router as media
from .apps import router as apps
from .instance import router as instance
from .accounts import router as accounts
from .statuses import router as statuses
from .timelines import router as timelines
from .notifications import router as notifications
from .lists import router as lists
from .markers import router as markers
from .conversations import router as conversations
from .pleroma import router as pleroma
from .pleroma import projection as reaction_formats_projection
from .accounts.preferences import projection as preferences_projection
from .accounts.statuses import projection as user_statuses_projection


def _projection_initializer(projection, handle_events, name):
    async def _init_projection(config: dict):
        await projection.init(config)
        await projection.rebuild()
        return asyncio.create_task(handle_events(), name=name)

    return _init_projection


async def init(config: dict, deactivate: List[str]) -> List[asyncio.Task]:
    running = []
    if any(router not in deactivate for router in ("accounts", "statuses")):
        await init_media_storage()

    for routers, init_fn in [(["accounts"],
                              _projection_initializer(preferences_projection,
                                                      preferences_projection.handle_events,
                                                      "c2s_v1_preferences")),
                             (["accounts"],
                              _projection_initializer(user_statuses_projection,
                                                      user_statuses_projection.handle_events,
                                                      "c2s_v1_user_statuses")),
                             (["pleroma"],
                              _projection_initializer(reaction_formats_projection,
                                                      reaction_formats_projection.handle_events,
                                                      "c2s_v1_reaction_formats"))]:
        if any(r not in deactivate for r in routers):
            running.append(await init_fn(config))

    for r in get_active({"apps": apps,
                         "instance": instance,
                         "accounts": accounts,
                         "statuses": statuses,
                         "timelines": timelines,
                         "notifications": notifications,
                         "lists": lists,
                         "markers": markers,
                         "media": media,
                         "conversations": conversations,
                         "pleroma": pleroma},
                        deactivate):
        r.init(config)

    return running


def mount_routers(parent, deactivate: List[str]) -> None:
    router = APIRouter(prefix="/v1", default_response_class=MastodonJSONResponse)
    for r in get_active({"apps": apps,
                         "instance": instance,
                         "accounts": accounts,
                         "statuses": statuses,
                         "timelines": timelines,
                         "notifications": notifications,
                         "lists": lists,
                         "markers": markers,
                         "media": media,
                         "conversations": conversations,
                         "pleroma": pleroma},
                        deactivate):
        router.include_router(r.router)
    parent.include_router(router)

