# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from typing import Optional

from profed.components.api.c2s.shared.media.upload import mastodon_type
from profed.core.media_storage import media_storage
from profed.models import MediaKind


def preview_of(file: dict) -> Optional[str]:
    kind = MediaKind.of(file["content_type"])
    scaled = next((variant
                   for variant in ("preview", "large", "wide", "icon", "small")
                   if variant in file["variants"]),
                  "small" if kind is MediaKind.video and file["width"] else None)

    return (media_storage().url_for(file["file_id"], scaled)
            if scaled is not None else
            file["url"]
            if kind is MediaKind.image else
            None)


def attachment_of(file: dict) -> dict:
    return {"id": file["file_id"],
            "type": mastodon_type(file["content_type"]),
            "url": file["url"],
            "preview_url": preview_of(file),
            "mime_type": file["content_type"],
            "filename": file["filename"],
            "description": file["description"],
            "meta": ({"original": {"width": file["width"], "height": file["height"]}}
                     if file["width"] or file["height"] else
                     None)}

