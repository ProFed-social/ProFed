# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from profed.core.persistence.projections import build_projection, with_emitted_at
from profed.topics import me_link_resolution as topic
from profed.topics.me_links_topic import link_parts
from profed.util import noop
from .storage import storage


async def remember_claim(object_id: str, payload: dict, emitted_at) -> None:
    await (await storage()).record_claim(*link_parts(object_id), payload["cycle"], payload["attempt"], emitted_at)


handle_events, rebuild, _ = build_projection(topic=topic,
                                             init=noop,
                                             on_snapshot_item=noop,
                                             event_handler_signature=with_emitted_at,
                                             on_message_type={"claimed": remember_claim})

