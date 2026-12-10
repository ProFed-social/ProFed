# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio
from typing import Optional
from profed.core.media_storage import variants
from .completion_handler import variant_added
from .download import should_redownload, download, emit_uploaded


def scale_image(media_id: str,
                variant: str,
                *,
                width: Optional[int] = None,
                height: Optional[int] = None) -> asyncio.Task:
    return asyncio.create_task(variants.scale_image(media_id,
                                                    variant,
                                                    width=width,
                                                    height=height,
                                                    on_complete=variant_added),
                               name=f"scale:{media_id}:{variant}")


def box_image(media_id: str, variant: str, *, edge: int) -> asyncio.Task:
    return asyncio.create_task(variants.box_image(media_id, variant, edge=edge, on_complete=variant_added),
                               name=f"box:{media_id}:{variant}")

