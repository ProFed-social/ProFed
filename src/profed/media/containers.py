# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later


def demuxer(content_type: str) -> str:
    return {"video/mp4": "mov",
            "video/quicktime": "mov",
            "audio/mp4": "mov",
            "audio/x-m4a": "mov",
            "video/webm": "matroska",
            "video/ogg": "ogg",
            "audio/ogg": "ogg",
            "audio/opus": "ogg",
            "application/ogg": "ogg",
            "audio/mpeg": "mp3",
            "audio/flac": "flac",
            "audio/wav": "wav",
            "audio/x-wav": "wav"}[content_type]


def muxer(content_type: str) -> str:
    return {"video/mp4": "mp4",
            "video/quicktime": "mov",
            "audio/mp4": "ipod",
            "audio/x-m4a": "ipod",
            "video/webm": "webm"}.get(content_type, demuxer(content_type))

