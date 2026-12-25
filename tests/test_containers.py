# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from profed.components.api.c2s.shared.media.upload import supported_types
from profed.media.containers import demuxer
from profed.models import MediaKind


def test_every_recording_we_take_is_read_as_what_it_claims_to_be():
    recordings = {content_type
                  for content_type in supported_types()
                  if MediaKind.of(content_type) in (MediaKind.video, MediaKind.audio)}

    assert {demuxer(content_type) for content_type in recordings} == {"mov", "matroska", "ogg", "mp3", "flac", "wav"}

