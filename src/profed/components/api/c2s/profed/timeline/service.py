# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import timedelta
from functools import partial

from profed.components.api.c2s.profed.timeline.grouping import timeline_blocks
from profed.components.api.c2s.shared.statuses import as_objects, hidden, user_timeline
from profed.components.api.c2s.shared.statuses.service import make_statuses
from profed.components.api.config import cfg
from profed.identity import actor_url_from_username


def max_depth() -> int:
    return 20


def dated(row) -> bool:
    return row["visible"] and row["emitted_at"] is not None


def recent(rows, shown, newest, window) -> list:
    def within(row):
        return row["emitted_at"] >= newest - window

    return [row
            for row in sorted((row for row in rows if dated(row) and row["url"] not in shown),
                              key=lambda row: int(row["mastodon_id"]),
                              reverse=True)
            if within(row)]


def newest_of(rows):
    return max((row["emitted_at"] for row in rows if dated(row)), default=None)


async def _activities(store, tree, viewer) -> list:
    urls = [row["url"] for row in tree if row["visible"]]

    return tree + (await store.boosts_in(urls, viewer=viewer, hide=("direct",)) if urls else [])


async def _changes(store, discussion_root, shown, viewer) -> list:
    tree = await store.descendants_of(discussion_root,
                                      max_depth(),
                                      viewer=viewer,
                                      hide=("direct",),
                                      break_on_author=False)
    rows = await _activities(store, tree, viewer)
    newest = newest_of(rows)

    if newest is None:
        return []

    return recent(rows, shown, newest, timedelta(hours=float(cfg["discussion_window_hours"])))


async def _build_block(row, viewer):
    store = await as_objects.storage()
    shown, placeholders = hidden.collapse(await store.thread_of(row["discussion"], viewer=viewer, hide=("direct",)))
    part_rows = sorted(shown + hidden.as_rows(placeholders), key=lambda part: int(part["mastodon_id"]))
    if not part_rows:
        return None
    parts = await make_statuses(part_rows, viewer)
    count = int(cfg["discussion_changes"])
    change_rows = await _changes(store, row["discussion"], {part["url"] for part in part_rows}, viewer)
    latest = change_rows[:count]
    changes = await make_statuses(latest, viewer) if latest else []
    return {"parts": parts, "changes": changes, "more": len(change_rows[count:]), "cursor": row["mastodon_id"]}


async def timeline(username, max_id=None, limit=20):
    viewer = actor_url_from_username(username)

    return timeline_blocks((await user_timeline.storage()).roots(username, viewer, hide=("direct",)),
                           max_id,
                           limit,
                           partial(_build_block, viewer=viewer))

