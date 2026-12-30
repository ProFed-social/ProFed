# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime, timezone

from profed.components.api.c2s.shared.media import storage
from profed.core.persistence.projections import build_projection, with_emitted_at
from profed.topics import media


async def init(config: dict) -> None:
    await storage.init(config)


async def prepared() -> None:
    await (await storage.storage()).ensure_schema()


async def stored(file_id: str, source: dict, uploaded_at: datetime) -> None:
    measures = source.get("metadata") or {}
    await (await storage.storage()).insert(file_id=file_id,
                                           url=source["url"],
                                           content_type=source["content_type"],
                                           size=source["size"],
                                           uploader=source["uploader"],
                                           uploaded_at=uploaded_at,
                                           source_url=source.get("source_url"),
                                           content_hash=source.get("content_hash"),
                                           last_modified=source.get("last_modified"),
                                           etag=source.get("etag"),
                                           width=measures.get("width"),
                                           height=measures.get("height"),
                                           filename=source.get("filename"),
                                           description=source.get("description"))


async def uploaded(object_id: str, payload: dict, emitted_at: datetime) -> None:
    await stored(object_id, payload, emitted_at)


async def variants_added(object_id: str, payload: dict, emitted_at: datetime) -> None:
    await (await storage.storage()).add_variants(object_id, sorted(payload))


async def described(object_id: str, payload: dict, emitted_at: datetime) -> None:
    await (await storage.storage()).describe(object_id, payload["description"])


async def deleted(object_id: str, payload: dict, emitted_at: datetime) -> None:
    await (await storage.storage()).delete(object_id)


async def uploaded_snapshot(item: dict) -> None:
    await stored(item["file_id"], item, datetime.now(timezone.utc))


handle_events, rebuild, _ = build_projection(topic=media,
                                             init=prepared,
                                             on_snapshot_item=uploaded_snapshot,
                                             on_message_type={"uploaded": uploaded,
                                                              "variants_added": variants_added,
                                                              "described": described,
                                                              "deleted": deleted},
                                             event_handler_signature=with_emitted_at)

