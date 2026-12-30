# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime

from profed.components.api.c2s.friendica.photos.albums import album_of
from profed.components.api.c2s.shared.media.shown import preview_of


def date_of(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%d %H:%M:%S")


def listed(picture: dict) -> dict:
    return {"id": picture["file_id"],
            "media-id": picture["file_id"],
            "created": date_of(picture["uploaded_at"]),
            "edited": date_of(picture["uploaded_at"]),
            "title": "",
            "desc": picture["description"] or "",
            "album": album_of(picture).name,
            "filename": picture["filename"] or "",
            "type": picture["content_type"],
            "width": picture["width"] or 0,
            "height": picture["height"] or 0,
            "datasize": picture["size"],
            "profile": int(picture["in_profile"]),
            "allow_cid": "",
            "deny_cid": "",
            "allow_gid": "",
            "deny_gid": "",
            "scale": 0,
            "scales": [{"id": picture["file_id"],
                        "scale": 0,
                        "link": picture["url"],
                        "width": picture["width"] or 0,
                        "height": picture["height"] or 0,
                        "size": picture["size"]}],
            "thumb": preview_of(picture),
            "profed": {"posts": picture["posts"],
                       "in_profile": picture["in_profile"],
                       "unused": picture["unused"]}}


def single(picture: dict) -> dict:
    return {**{key: value for key, value in listed(picture).items() if key != "thumb"},
            "link": [picture["url"], preview_of(picture)],
            "friendica_activities": [],
            "friendica_comments": [],
            "rights_mismatch": False}

