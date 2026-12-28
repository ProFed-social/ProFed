# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime
from profed.federation.claims import make_claims
from profed.topics import reactions_resolution
from .storage import storage


async def learned(object_url: str, payload: dict) -> None:
    if payload.get("stable_since"):
        await (await storage()).record_reading(object_url,
                                               datetime.fromisoformat(payload["stable_since"]),
                                               payload.get("content_hash"))


handle_events, rebuild = make_claims(reactions_resolution, storage, learned)

