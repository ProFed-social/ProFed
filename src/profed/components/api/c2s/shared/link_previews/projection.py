# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from profed.core.persistence.projections import build_projection
from profed.topics import link_previews as topic
from profed.topics.link_previews_topic import check_states
from profed.util import noop
from . import storage


async def init(config: dict) -> None:
    await storage.init(config)


async def ensure_schema() -> None:
    await (await storage.storage()).ensure_schema()


async def remember(object_id: str, payload: dict) -> None:
    await (await storage.storage()).upsert(object_id, payload["card"])


async def forget(object_id: str, payload: dict) -> None:
    await (await storage.storage()).delete(object_id)


def handlers() -> dict:
    return {**{state: forget for state in check_states() - {"fetched", "unchanged", "unreachable"}},
            "fetched": remember,
            "deleted": forget}


handle_events, rebuild, _ = build_projection(topic=topic,
                                             init=ensure_schema,
                                             on_snapshot_item=noop,
                                             on_message_type=handlers())

