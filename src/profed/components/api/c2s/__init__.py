# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later


import asyncio
from typing import List
from profed.core.media_storage import init_media_storage
from profed.components.api.active_routers import narrow_deactivate_routers
from profed.components.api.c2s.shared.actors import projection as actors_projection
from profed.components.api.c2s.shared.follows import projection as follows_projection
from profed.components.api.c2s.shared.known_accounts import projection as known_accounts_projection
from profed.components.api.c2s.shared.known_servers import projection as known_servers_projection
from profed.components.api.c2s.shared.link_previews import projection as link_previews_projection
from profed.components.api.c2s.shared.me_links import projection as me_links_projection
from profed.components.api.c2s.shared.organizations import projection as organizations_projection
from profed.components.api.c2s.shared import instance_key as instance_key_projection
from profed.components.api.c2s.shared.media import projection as media_projection
from profed.components.api.c2s.shared.statuses import projection as statuses_projection
from profed.components.api.c2s.shared.statuses import compressor as statuses_compressor
from profed.components.api.c2s.shared.statuses import sweeper as statuses_sweeper
from profed.components.api.c2s.shared.bookmarks import projection as bookmarks_projection
from profed.components.api.c2s.shared.conversations import projection as conversations_projection
from . import oauth
from . import friendica, v1, v2, profed
from .router import mount_routers

__all__ = ["init", "mount_routers"]


def _projection_initializer(projection, handle_events, name):
    async def _init(config: dict):
        await projection.init(config)
        await projection.rebuild()
        return asyncio.create_task(handle_events(), name=name)
    return _init


def _background_task_initializer(task, config_key):
    async def _init(config: dict):
        return task.start({k[len(config_key)+1:]: v for k, v in config.items() if k.startswith(config_key)})
    return _init


def _media_projection_initializer(projection, handle_events):
    _projection_init = _projection_initializer(projection, handle_events, "c2s_media")

    async def _init(config: dict):
        await init_media_storage()
        return await _projection_init(config)
    return _init


async def init(config: dict, deactivate: List[str]) -> List[asyncio.Task]:
    running = []
    v1_deactivate = narrow_deactivate_routers("v1_", deactivate)
    v2_deactivate = narrow_deactivate_routers("v2_", deactivate)
    for routers, init_fn in [(["v1_search",
                               "v1_accounts",
                               "v1_statuses",
                               "v1_pleroma",
                               "profed_reactions",
                               "v1_timelines",
                               "v2_search"],
                              _projection_initializer(known_accounts_projection,
                                                      known_accounts_projection.handle_events,
                                                      "c2s_known_accounts")),
                             (["v1_accounts",
                               "profed_organizations",
                               "oauth",
                               "v1_media",
                               "friendica_photos",
                               "profed_media"],
                              _projection_initializer(actors_projection,
                                                      actors_projection.handle_account_events,
                                                      "c2s_actor")),
                             (["v1_accounts"],
                              _projection_initializer(follows_projection,
                                                      follows_projection.handle_events,
                                                      "c2s_follows")),
                             (["v1_pleroma", "v1_accounts"],
                              _projection_initializer(known_servers_projection,
                                                      known_servers_projection.handle_events,
                                                      "c2s_known_servers")),
                             (["v1_search", "v1_accounts", "v2_search"],
                              _projection_initializer(me_links_projection,
                                                      me_links_projection.handle_events,
                                                      "c2s_me_links")),
                             (["v1_search", "v1_accounts", "v1_timelines", "v2_search"],
                              _projection_initializer(instance_key_projection,
                                                      instance_key_projection.handle_events,
                                                      "c2s_instance_key")),
                             (["v1_timelines",
                               "v1_statuses",
                               "v1_pleroma",
                               "profed_reactions",
                               "v1_accounts",
                               "v1_media",
                               "profed_timeline",
                               "friendica_photos",
                               "profed_media"],
                              _projection_initializer(statuses_projection,
                                                      statuses_projection.handle_events,
                                                      "c2s_statuses")),
                             (["v1_timelines",
                               "v1_statuses",
                               "v1_pleroma",
                               "profed_reactions",
                               "v1_accounts",
                               "profed_timeline"],
                              _projection_initializer(link_previews_projection,
                                                      link_previews_projection.handle_events,
                                                      "c2s_link_previews")),
                             (["v1_timelines",
                               "v1_statuses",
                               "v1_pleroma",
                               "profed_reactions",
                               "v1_accounts",
                               "profed_timeline"],
                              _projection_initializer(conversations_projection,
                                                      conversations_projection.handle_events,
                                                      "c2s_conversations")),
                             (["v1_timelines",
                               "v1_statuses",
                               "v1_pleroma",
                               "profed_reactions",
                               "v1_accounts",
                               "v1_lists",
                               "profed_timeline"],
                              _projection_initializer(bookmarks_projection,
                                                      bookmarks_projection.handle_events,
                                                      "c2s_bookmarks")),
                             (["v1_timelines",
                               "v1_statuses",
                               "v1_pleroma",
                               "profed_reactions",
                               "v1_accounts",
                               "profed_timeline"],
                              _background_task_initializer(statuses_compressor, "compression")),
                             (["v1_timelines",
                               "v1_statuses",
                               "v1_pleroma",
                               "profed_reactions",
                               "v1_accounts",
                               "profed_timeline"],
                              _background_task_initializer(statuses_sweeper, "sweeping")),
                             (["v1_media", "v2_media", "v1_statuses", "friendica_photos", "profed_media"],
                              _media_projection_initializer(media_projection, media_projection.handle_events))]:
        if any(r not in deactivate for r in routers):
            running.append(await init_fn(config))
    running.append(await oauth.init_tokens())
    running.append(await _projection_initializer(organizations_projection,
                                                 organizations_projection.handle_events,
                                                 "c2s_organizations")(config))
    if "oauth" not in deactivate:
        running.extend(await oauth.init(config))
    running.extend(await v1.init(config, v1_deactivate))
    await v2.init(config, v2_deactivate)
    await friendica.init(config, narrow_deactivate_routers("friendica_", deactivate))
    await profed.init(config, narrow_deactivate_routers("profed_", deactivate))
    return running

