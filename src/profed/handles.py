# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import re
from uuid import uuid4


def valid_segment(segment: str) -> bool:
    return re.fullmatch(r"[a-z0-9](?:[a-z0-9_-]*[a-z0-9])?", segment) is not None


def organization_handle(segment: str, parent: str | None = None) -> str:
    return f"{segment}.{parent}" if parent else f"{segment}_"


def segments_of(handle: str) -> list[str]:
    return handle[:-1].split(".")[::-1]


def new_organization_id() -> str:
    return f"{uuid4().hex}_"


def is_marked_as_organization(name: str) -> bool:
    return name.endswith("_")


def is_organization_handle(handle: str) -> bool:
    return is_marked_as_organization(handle) and all(valid_segment(segment) for segment in handle[:-1].split("."))


def moderation_handle() -> str:
    return organization_handle("mod")

