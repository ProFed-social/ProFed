# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime

from profed.core.persistence.projections import build_projection, with_emitted_at
from profed.identity import actor_url_from_username, is_local_actor_url
from profed.topics import timeline

from . import as_objects, user_timeline
from .position import placed


async def init(config: dict) -> None:
    await as_objects.init(config)
    await user_timeline.init(config)


async def _init() -> None:
    await (await as_objects.storage()).ensure_schema()
    await (await user_timeline.storage()).ensure_schema()


def _edge(reference: dict | None) -> tuple[str, str | None, str | None]:
    return ((reference["kind"], reference["url"], reference.get("emoji"))
            if reference and reference["kind"] in ("announce", "like") else
            ("content", None, None))


def _addressed(payload: dict) -> bool:
    return (_edge(payload.get("reference"))[0] == "content" and
            actor_url_from_username(payload["username"]) in payload.get("recipients", []))


def audience(data: dict) -> dict:
    return {"visibility": data.get("visibility", "public"),
            "recipients": [recipient
                           for recipient in data.get("recipients", [])
                           if is_local_actor_url(recipient)]}


async def store(data: dict) -> None:
    await (await as_objects.storage()).upsert(data["status"]["id"],
                                              data["status_id"],
                                              data.get("actor_url", ""),
                                              data["status"],
                                              *_edge(data.get("reference")),
                                              **audience(data),
                                              emitted_at=data.get("emitted_at"))
    await (await as_objects.storage()).replace_links(data["status_id"], data.get("links", []))


async def _apply_item(data: dict) -> None:
    await store(data)
    await (await user_timeline.storage()).add(data["username"], data["status_id"], _addressed(data))


async def _on_store(object_id: str, payload: dict, emitted_at: datetime) -> None:
    await _apply_item(placed(payload, emitted_at))


async def edit(data: dict) -> None:
    await store(data)
    await (await as_objects.storage()).update_content(data["status_id"],
                                                      data["status"],
                                                      data["status"].get("edited_at"))


async def _on_update(object_id: str, payload: dict, emitted_at: datetime) -> None:
    await edit(placed(payload, emitted_at))


async def react(data: dict) -> None:
    await (await as_objects.storage()).upsert(data["status"]["id"],
                                              data["status_id"],
                                              data.get("actor_url", ""),
                                              data["status"],
                                              *_edge(data.get("reference")))


async def _on_react(object_id: str, payload: dict, emitted_at: datetime) -> None:
    await react(placed(payload, emitted_at))


async def _on_delete(object_id: str, payload: dict, emitted_at: datetime) -> None:
    url = payload["status_id"]
    await (await as_objects.storage()).delete(url)
    await (await user_timeline.storage()).remove_object(url)


handle_events, rebuild, _ = build_projection(topic=timeline,
                                             init=_init,
                                             on_snapshot_item=_apply_item,
                                             on_message_type={"Create": _on_store,
                                                              "Update": _on_update,
                                                              "Delete": _on_delete,
                                                              "Announce": _on_store,
                                                              "Like": _on_react},
                                             event_handler_signature=with_emitted_at)

