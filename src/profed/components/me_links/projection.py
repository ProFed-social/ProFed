# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime
from profed.core.persistence.projections import build_projection
from profed.topics import me_links as topic
from profed.federation.refresh import due_at
from profed.topics.me_links_topic import CHECK_STATES, link_parts
from profed.util import noop
from .storage import storage


_config = {}


def configure(config: dict) -> None:
    global _config
    _config = config


def _checked(state: str):
    async def record(object_id: str, payload: dict) -> None:
        def r(payload: dict) -> dict:
            return {"checked_at": datetime.fromisoformat(payload["checked_at"]),
                    "stable_since": datetime.fromisoformat(payload["stable_since"]),
                    "last_modified": payload.get("last_modified")}

        async def verify(actor_url, link_url, row, payload):
            await (await storage()).record_verification(actor_url,
                                                        link_url,
                                                        state,
                                                        payload.get("cycle", 0),
                                                        row["checked_at"],
                                                        row["stable_since"],
                                                        due_at(row, _config, row["checked_at"]),
                                                        row["last_modified"],
                                                        payload.get("etag"),
                                                        payload.get("content_hash"))

        await verify(*link_parts(object_id), r(payload), payload)

    return record


async def _deleted(object_id: str, payload: dict) -> None:
    async def forget(actor_url, link_url):
        await (await storage()).forget_verification(actor_url, link_url)

    await forget(*link_parts(object_id))


HANDLERS = dict({state: _checked(state) for state in CHECK_STATES}, deleted=_deleted)


handle_events, rebuild, _ = build_projection(topic=topic,
                                             init=noop,
                                             on_snapshot_item=noop,
                                             on_message_type=HANDLERS)

