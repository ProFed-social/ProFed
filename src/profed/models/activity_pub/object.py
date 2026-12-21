# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from typing import ClassVar

from pydantic import Field

from .activity_streams import ActivityStreamsObject
from .vocabulary import public_collection


class Note(ActivityStreamsObject):
    _base_context: ClassVar[list[str | dict[str, str]]] = \
            ["https://www.w3.org/ns/activitystreams",
             {"profed": "https://profed.social/ns#",
              "filename": "profed:filename",
              "sensitive": "https://www.w3.org/ns/activitystreams#sensitive"}]

    type: str = "Note"
    attributedTo: str | list[str]
    content: str
    summary: str | None = None
    sensitive: bool | None = None
    inReplyTo: str | None = None
    published: str
    attachment: list[dict] | None = None
    to: list[str] = Field(default_factory=lambda: [public_collection()])
    tag: list[dict] = []
    cc: list[str] = []

