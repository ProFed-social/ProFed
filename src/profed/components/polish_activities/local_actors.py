# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from profed.core.persistence.projections import build_projection
from profed.federation.local_actors import on_local_actors
from profed.identity import acct_from_username, actor_url_from_username
from profed.util import noop

from . import storage


async def changed(object_id: str, payload: dict) -> None:
    await (await storage.storage()).remember_actor(acct_from_username(payload["preferredUsername"]), payload["id"])


async def deleted(object_id: str, payload: dict) -> None:
    await (await storage.storage()).forget_actor(actor_url_from_username(object_id))


def projected(topic: dict) -> tuple:
    return build_projection(topic=topic,
                            init=noop,
                            on_snapshot_item=noop,
                            on_message_type={"created": changed, "updated": changed, "deleted": deleted})


handle_events, rebuild, _ = on_local_actors(projected)

