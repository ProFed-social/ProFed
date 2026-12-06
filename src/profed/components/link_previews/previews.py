# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime
from profed.core.persistence.projections import build_projection
from profed.federation.refresh import due_at
from profed.topics import link_previews as topic
from profed.util import noop
from .config import cfg
from .storage import storage


def checked(payload: dict) -> dict:
    return {"checked_at": datetime.fromisoformat(payload["checked_at"]),
            "stable_since": datetime.fromisoformat(payload["stable_since"]),
            "last_modified": payload.get("last_modified")}


def card_due(row: dict) -> datetime:
    return due_at(row, cfg, row["checked_at"])


def tombstone_due(row: dict) -> datetime:
    return row["checked_at"] + cfg["absent_wait"]


def preview_handler(state: str, due):
    async def record(object_id: str, payload: dict) -> None:
        async def store(row):
            await (await storage()).record_preview(object_id,
                                                   state,
                                                   payload.get("cycle", 0),
                                                   payload.get("card"),
                                                   row["checked_at"],
                                                   row["stable_since"],
                                                   due(row),
                                                   row["last_modified"],
                                                   payload.get("etag"),
                                                   payload.get("content_hash"))

        await store(checked(payload))

    return record


def failure_handler(state: str, due):
    async def record(object_id: str, payload: dict) -> None:
        async def store(row):
            await (await storage()).record_failure(object_id,
                                                   state,
                                                   payload.get("cycle", 0),
                                                   row["checked_at"],
                                                   due(row),
                                                   payload.get("failures", 0))

        await store(checked(payload))

    return record


async def forget(object_id: str, payload: dict) -> None:
    await (await storage()).forget_preview(object_id)


def handlers() -> dict:
    return {**{state: preview_handler(state, due)
               for state, due in (("fetched", card_due),
                                  ("absent", tombstone_due),
                                  ("gone", tombstone_due),
                                  ("lost", tombstone_due))},
            "unchanged": failure_handler("unchanged", card_due),
            "unreachable": failure_handler("unreachable", card_due),
            "deleted": forget}


handle_events, rebuild, _ = build_projection(topic=topic,
                                             init=noop,
                                             on_snapshot_item=noop,
                                             on_message_type=handlers())

