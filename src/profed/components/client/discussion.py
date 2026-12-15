# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from itertools import groupby
from typing import Optional

COOKIE = "profed_tree_levels"

MOST = 5

FEWEST = 2


def levels(cookie: Optional[str]) -> int:
    return min(max(int(cookie), FEWEST), MOST) if cookie and cookie.isdigit() else MOST


def view(focus: dict, context: dict, depth: int) -> dict:
    structure = context["profed"]
    known = [*context.get("ancestors", []), focus, *context.get("descendants", [])]
    statuses = {status["id"]: status for status in known}
    page = structure["replies"]
    inside = {unit["parts"][0] for unit in page}
    children: dict = {}

    for unit in page:
        children.setdefault(unit["parent"], []).append(unit)

    def parts(unit):
        return [statuses[id] for id in unit["parts"]]

    def quoted(unit):
        return statuses.get(unit["quote"]) if unit["quote"] else None

    def node(unit):
        return {"parts": parts(unit),
                "quote": quoted(unit),
                "count": unit["count"],
                "level": unit["level"],
                "deeper": unit["level"] >= depth,
                "replies": [node(child) for child in children.get(unit["parts"][0], [])]}

    roots = [unit for unit in page if unit["parent"] not in inside]
    head = structure["focus"]["parts"][0]
    top = parts([*structure["ancestors"], structure["focus"]][0])[0]

    return {"missing_parent": top["url"] if (top.get("pleroma") or {}).get("parent_visible") is False else None,
            "ancestors": [{"parts": parts(unit), "quote": quoted(unit), "others": unit["others"]}
                          for unit in structure["ancestors"]],
            "focus": {"parts": parts(structure["focus"]),
                      "quote": quoted(structure["focus"]),
                      "selected": focus["id"],
                      "count": structure["focus"]["count"]},
            "replies": [node(unit) for unit in roots if unit["parent"] == head],
            "groups": [{"parent": parent, "nodes": [node(unit) for unit in group]}
                       for parent, group in groupby(roots, key=lambda unit: unit["parent"])],
            "rest": structure["focus"]["count"] - sum(1 + (unit["count"] if unit["level"] >= depth else 0)
                                                      for unit in page),
            "next": structure["next"]}

