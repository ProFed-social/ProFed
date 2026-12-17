# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from typing import Optional

from profed.components.api.c2s.shared.statuses import as_objects
from profed.components.api.c2s.shared.statuses.service import make_statuses


async def resolve(q: str, resolve: bool = False, limit: int = 20, viewer: Optional[str] = None) -> dict:
    async def resolved_from_row(row, viewer):
        return ({"statuses": await make_statuses([row], viewer)}
                if row is not None and row["visible"] and row["content"] is not None else
                {}) 

    return await resolved_from_row(row=(await (await as_objects.storage()).get_by_url(q, viewer)
                                        if q.startswith(("https://", "http://")) else
                                        None),
                                   viewer=viewer)

