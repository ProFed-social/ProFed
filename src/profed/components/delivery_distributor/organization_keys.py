# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from profed.core.persistence.projections import build_projection
from profed.topics import organizations
from profed.util import noop

from . import storage


async def founded(object_id: str, payload: dict) -> None:
    await (await storage.storage()).upsert_user_key(payload["handle"],
                                                    payload["public_key_pem"],
                                                    payload["private_key_pem"])


handle_events, rebuild, _ = build_projection(topic=organizations,
                                             init=noop,
                                             on_snapshot_item=noop,
                                             on_message_type={"founded": founded})

