# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from typing import Any, Optional

from .audience import about_its_actor, id_of


def address(value: Any) -> Optional[str]:
    def secure(found: Optional[str]) -> Optional[str]:
        return found if isinstance(found, str) and found.startswith("https://") else None

    return secure(id_of(value))


def moved_to(actor: dict) -> Optional[str]:
    return address(actor.get("movedTo"))


def also_known_as(actor: dict) -> list[str]:
    def listed(stated: Any) -> list:
        return stated if isinstance(stated, list) else [stated]

    return [known for known in map(address, listed(actor.get("alsoKnownAs"))[:256]) if known is not None]


def moving(activity: dict) -> Optional[tuple[str, str]]:
    def between(source: Optional[str], target: Optional[str]) -> Optional[tuple[str, str]]:
        return (source, target) if source is not None and target is not None and source != target else None

    return (between(address(activity.get("actor")), address(activity.get("target")))
            if activity.get("type") == "Move" and about_its_actor(activity) else
            None)

