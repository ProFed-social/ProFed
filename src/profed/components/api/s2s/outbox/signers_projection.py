# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime, timezone
from profed.core.persistence.projections import build_projection
from profed.models.activity_pub.public_key import key_address, public_key_pem
from profed.topics import remote_actors
from .signers_storage import init as init_storage, storage


async def init(config: dict) -> None:
    await init_storage(config)


async def _init() -> None:
    await (await storage()).ensure_schema()


async def _store_signer(actor_url: str, actor_data: dict, fetched_at: str | datetime) -> None:
    pem = public_key_pem(actor_data)
    if pem is not None:
        await (await storage()).upsert(actor_url,
                                       key_address(actor_url, actor_data),
                                       actor_data.get("type") or "",
                                       pem,
                                       (datetime.fromisoformat(fetched_at)
                                        if isinstance(fetched_at, str) else
                                        fetched_at))


async def _discovered(object_id: str, payload: dict) -> None:
    await _store_signer(payload["actor_url"],
                        payload.get("actor_data") or {},
                        payload.get("last_webfinger_at", datetime.now(timezone.utc).isoformat()))


async def _discovered_snapshot(item: dict) -> None:
    await _store_signer(item["actor_url"],
                        item.get("actor_data") or {},
                        item.get("last_webfinger_at", datetime.now(timezone.utc).isoformat()))


handle_user_events, rebuild, reset_last_seen = build_projection(topic=remote_actors,
                                                                init=_init,
                                                                on_snapshot_item=_discovered_snapshot,
                                                                on_message_type={"discovered": _discovered})

