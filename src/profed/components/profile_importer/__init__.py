# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from profed.core.media_storage import init_media_storage
from profed.core.readiness import Ready
from .importer import run_import
from .normalizer import DEFAULT_USERNAME, DEFAULT_NAME, DEFAULT_SUMMARY


async def ProfileImporter(config: dict, ready: Ready) -> None:
    url = config.get("url", "").strip()
    if not url:
        raise ValueError("[profile_importer] 'url' is required")

    ready()

    await init_media_storage()
    await run_import(config.get("username", DEFAULT_USERNAME).strip(),
                     url,
                     config.get("name", DEFAULT_NAME),
                     config.get("summary", DEFAULT_SUMMARY))

