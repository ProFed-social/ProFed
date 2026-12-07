# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from profed.core.persistence.projections import build_projection
from profed.identity import is_local_actor_url
from profed.topics import timeline
from profed.components.api.c2s.shared.statuses import as_objects, user_timeline


async def init(config: dict) -> None:
    await as_objects.init(config)
    await user_timeline.init(config)


async def _init() -> None:
    await (await as_objects.storage()).ensure_schema()
    await (await user_timeline.storage()).ensure_schema()


_EDGE_KINDS = {"announce", "like"}


def _edge(reference: dict | None) -> tuple[str, str | None, str | None]:
    return ((reference["kind"], reference["url"], reference.get("emoji"))
            if reference and reference["kind"] in _EDGE_KINDS else
            ("content", None, None))


async def _store(username: str,
                 url: str,
                 actor_url: str,
                 status: dict,
                 reference: dict | None,
                 visibility: str,
                 recipients: list[str],
                 emitted_at: str | None,
                 links: list[str]) -> None:
    await (await as_objects.storage()).upsert(status["id"],
                                              url,
                                              actor_url,
                                              status,
                                              *_edge(reference),
                                              visibility=visibility,
                                              recipients=[recipient
                                                          for recipient in recipients
                                                          if is_local_actor_url(recipient)],
                                              emitted_at=emitted_at)
    await (await as_objects.storage()).replace_links(url, links)
    await (await user_timeline.storage()).add(username, url)


async def _apply_item(data: dict) -> None:
    await _store(data["username"],
                 data["status_id"],
                 data.get("actor_url", ""),
                 data["status"],
                 data.get("reference"),
                 data.get("visibility", "public"),
                 data.get("recipients", []),
                 data.get("emitted_at"),
                 data.get("links", []))


async def _on_store(object_id: str, payload: dict) -> None:
    await _store(payload["username"],
                 payload["status_id"],
                 payload.get("actor_url", ""),
                 payload["status"],
                 payload.get("reference"),
                 payload.get("visibility", "public"),
                 payload.get("recipients", []),
                 payload.get("emitted_at"),
                 payload.get("links", []))



async def _on_update(object_id: str, payload: dict) -> None:
    status = payload["status"]
    url = payload["status_id"]
    await (await as_objects.storage()).upsert(status["id"],
                                              url,
                                              payload.get("actor_url", ""),
                                              status,
                                              *_edge(payload.get("reference")))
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


async def _rebuild_finished() -> None:
    (await as_objects.storage()).rebuild_finished()
    (await user_timeline.storage()).rebuild_finished()


handle_events, rebuild, _ = \
    build_projection(topic=timeline,
                     init=_init,
                     rebuild_finished=_rebuild_finished,
                     on_snapshot_item=_apply_item,
                     on_message_type={"Create": _on_store,
                                      "Update": _on_update,
                                      "Delete": _on_delete,
                                      "Announce": _on_store,
                                      "Like": _on_react})

