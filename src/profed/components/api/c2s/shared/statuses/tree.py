# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import base64
import json
from functools import cache

from profed.components.api.c2s.shared.statuses import hidden

COUNTED = ("public", "unlisted")

PAGE = 20


def written(row: dict) -> tuple:
    return row["content"]["status"].get("created_at", ""), int(row["mastodon_id"])


def collapsed(rows: list) -> list:
    shown, placeholders = hidden.collapse(rows)
    parents = {placeholder["url"]: placeholder["in_reply_to"] for placeholder in placeholders}
    return [*shown, *({**row, "in_reply_to": parents[row["url"]]} for row in hidden.as_rows(placeholders))]


def top_down(rows: list) -> list:
    position = {row["url"]: index for index, row in enumerate(rows)}
    return sorted(collapsed(rows), key=lambda row: position[row["url"]])


def depth_first(rows: list, top: str) -> list:
    nodes = sorted([row for row in collapsed(rows) if row["url"] != top], key=written)
    known = {row["url"] for row in nodes} | {top}
    children: dict = {}

    for row in nodes:
        children.setdefault(row["in_reply_to"] if row["in_reply_to"] in known else top, []).append(row)

    def below(url):
        return [entry for row in children.get(url, []) for entry in [row, *below(row["url"])]]

    return below(top)


def joined(row: dict, above) -> bool:
    return (above is not None and
            bool(row.get("visible")) and
            bool(above.get("visible")) and
            row["actor_url"] == above["actor_url"])


def runs(chain: list) -> list:
    starts = [index for index, row in enumerate(chain) if index == 0 or not joined(row, chain[index - 1])]
    return [chain[start:end] for start, end in zip(starts, [*starts[1:], len(chain)])]


def counted(row: dict) -> bool:
    return (row.get("status") or {}).get("visibility") in COUNTED


def centered(threads: list, top: str, rows: list, levels: int, replies: dict) -> dict:
    nodes = collapsed(rows)
    by_url = {row["url"]: row for row in nodes}

    def parent(row):
        return by_url.get(row["in_reply_to"])

    def head(row):
        return head(parent(row)) if joined(row, parent(row)) else row

    heads = {row["url"]: head(row)["url"] for row in nodes}
    units: dict = {}

    for row in sorted(nodes, key=written):
        units.setdefault(heads[row["url"]], []).append(row)

    def owner(key):
        above = parent(by_url[key])
        return heads[above["url"]] if above is not None else top

    children: dict = {}

    for key in sorted((key for key in units if key != top), key=lambda key: written(by_url[key])):
        children.setdefault(owner(key), []).append(key)

    @cache
    def size(key):
        return sum(1 + size(child) for child in children.get(key, []))

    def quote(row, unit):
        replied = next((part for part in unit if part["url"] == row["in_reply_to"]), None)
        return replied if replied is not None and replied is not unit[-1] else None

    def entry(key, above, level, path):
        return {"parts": units[key],
                "parent": by_url[above],
                "level": level,
                "quote": quote(by_url[key], units[owner(key)]),
                "count": size(key),
                "path": path}

    def replies_of(key, level, path):
        return [node
                for child in children.get(key, [])
                for below in [[*path, written(by_url[child])]]
                for node in [entry(child, key, level, below),
                             *(replies_of(child, level + 1, below) if level < levels else [])]]

    def others(thread, below):
        return max(sum(replies.get(part["url"], 0) for part in thread) -
                   sum(counted(child) for child in [*thread[1:], below]),
                   0)

    belows = [*(thread[0] for thread in threads[1:]), by_url[top]]

    return {"ancestors": [{"parts": thread,
                           "quote": quote(thread[0], above) if above else None,
                           "others": others(thread, below)}
                          for thread, above, below in zip(threads, [[], *threads], belows)],
            "focus": {"parts": units[top],
                      "quote": quote(by_url[top], threads[-1]) if threads else None,
                      "count": size(top)},
            "replies": replies_of(top, 1, [])}


def page(replies: list, after: list, size: int = PAGE) -> tuple:
    rest = [unit for unit in replies if unit["path"] > after]
    return rest[:size], rest[size - 1]["path"] if len(rest) > size else None


def cursor(path: list) -> str:
    return base64.urlsafe_b64encode(json.dumps(path).encode()).decode().rstrip("=")


def position(token: str) -> list:
    def steps():
        return json.loads(base64.urlsafe_b64decode(token + "=" * (-len(token) % 4)))

    return [(str(written), int(id)) for written, id in steps()] if token else []


def envelope(structure: dict, following=None) -> dict:
    def ids(parts):
        return [str(part["mastodon_id"]) for part in parts]

    def mark(row):
        return str(row["mastodon_id"]) if row is not None else None

    return {"ancestors": [{"parts": ids(unit["parts"]), "quote": mark(unit["quote"]), "others": unit["others"]}
                          for unit in structure["ancestors"]],
            "focus": {"parts": ids(structure["focus"]["parts"]),
                      "quote": mark(structure["focus"]["quote"]),
                      "count": structure["focus"]["count"]},
            "replies": [{"parts": ids(unit["parts"]),
                         "parent": mark(unit["parent"]),
                         "level": unit["level"],
                         "quote": mark(unit["quote"]),
                         "count": unit["count"]}
                        for unit in structure["replies"]],
            "next": cursor(following) if following is not None else None}

