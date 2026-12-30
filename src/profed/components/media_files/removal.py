# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import logging

from profed.core.media_storage import media_storage
from profed.core.persistence.projections import build_projection
from profed.topics import media
from profed.util import noop


logger = logging.getLogger(__name__)


async def removed(file_id: str, payload: dict) -> None:
    try:
        await media_storage().delete(file_id)
    except OSError as error:
        logger.error("media_files: %s stays on the disk until the next start: %s", file_id, error)


handle_events, rebuild, _ = build_projection(topic=media,
                                             init=noop,
                                             on_snapshot_item=noop,
                                             on_message_type={"deleted": removed})

