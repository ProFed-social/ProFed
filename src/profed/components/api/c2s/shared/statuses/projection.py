# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from profed.core.persistence.projections import build_projection
from profed.identity import actor_url_from_username, is_local_actor_url
from profed.topics import timeline

from . import as_objects, user_timeline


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


def _audience(data: dict) -> dict:
    return {"visibility": data.get("visibility", "public"),
            "recipients": [recipient
                           for recipient in data.get("recipients", [])
                           if is_local_actor_url(recipient)]}


def _dated(data: dict) -> dict:
    return ({**data["status"], "created_at": data["emitted_at"]}
            if _edge(data.get("reference"))[0] == "announce" and data.get("emitted_at") else
            data["status"])


async def _apply_item(data: dict) -> None:
    url = data["status_id"]
    await (await as_objects.storage()).upsert(data["status"]["id"],
                                              url,
                                              data.get("actor_url", ""),
                                              _dated(data),
                                              *_edge(data.get("reference")),
                                              **_audience(data),
                                              emitted_at=data.get("emitted_at"))
    await (await as_objects.storage()).replace_links(url, data.get("links", []))
    await (await user_timeline.storage()).add(data["username"], url, _addressed(data))


async def _on_store(object_id: str, payload: dict) -> None:
    await _apply_item(payload)


async def _on_update(object_id: str, payload: dict) -> None:
    status = payload["status"]
    url = payload["status_id"]
    await (await as_objects.storage()).upsert(status["id"],
                                              url,
                                              payload.get("actor_url", ""),
                                              status,
                                              *_edge(payload.get("reference")),
                                              **_audience(payload))
    await (await as_objects.storage()).update_content(url, status, status.get("edited_at"))
    await (await as_objects.storage()).replace_links(url, payload.get("links", []))


async def _on_react(object_id: str, payload: dict) -> None:
    status = payload["status"]
    await (await as_objects.storage()).upsert(status["id"],
                                              payload["status_id"],
                                              payload.get("actor_url", ""),
                                              status,
                                              *_edge(payload.get("reference")))


async def _on_delete(object_id: str, payload: dict) -> None:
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
                                                              "Like": _on_react})

