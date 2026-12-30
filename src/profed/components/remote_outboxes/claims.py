# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime

from profed.federation.claims import make_claims
from profed.topics import remote_outbox_resolution

from .storage import storage


async def learned(actor_url: str, payload: dict) -> None:
    if payload.get("looked_at"):
        await (await storage()).record_look(actor_url,
                                            datetime.fromisoformat(payload["looked_at"]),
                                            datetime.fromisoformat(payload["next_due_at"]))


handle_events, rebuild = make_claims(remote_outbox_resolution, storage, learned)

