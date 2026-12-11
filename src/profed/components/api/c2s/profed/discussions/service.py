# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from profed.components.api.c2s.shared.statuses import as_objects, hidden
from profed.components.api.c2s.shared.statuses.service import make_statuses


MAX_DEPTH = 20


def parent_of(shown, placeholders) -> dict:
    return {**{row["url"]: row["in_reply_to"] for row in shown},
            **{placeholder["url"]: placeholder["in_reply_to"] for placeholder in placeholders}}


def children_of(rows, parents) -> dict:
    known = {row["url"] for row in rows}
    grouped: dict = {}

    for row in rows:
        parent = parents.get(row["url"])
        grouped.setdefault(parent if parent in known else None, []).append(row)

    return grouped


def nodes_below(grouped, parent, statuses) -> list:
    return [{"status": statuses[row["url"]], "replies": nodes_below(grouped, row["url"], statuses)}
            for row in grouped.get(parent, [])]


async def discussion(url, viewer) -> list:
    store = await as_objects.storage()
    root = await store.discussion_root_of(url, MAX_DEPTH)

    if root is None:
        return []

    tree = await store.descendants_of(root, MAX_DEPTH, False, viewer=viewer, hide=("direct",))
    shown, placeholders = hidden.collapse(tree)
    rows = sorted(shown + hidden.as_rows(placeholders), key=lambda row: int(row["mastodon_id"]))

    if not rows:
        return []

    statuses = dict(zip([row["url"] for row in rows], await make_statuses(rows, viewer)))

    return nodes_below(children_of(rows, parent_of(shown, placeholders)), None, statuses)

