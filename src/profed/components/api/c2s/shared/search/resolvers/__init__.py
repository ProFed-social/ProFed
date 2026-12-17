# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio
from typing import Optional

from . import accounts, statuses


def resolvers() -> dict:
    return {"accounts": accounts.resolve, "statuses": statuses.resolve}


async def resolve_search(q: str,
                         t: Optional[str] = None,
                         resolve: bool = False,
                         limit: int = 20,
                         viewer: Optional[str] = None) -> dict:
    async def results(q, t, resolve, limit, viewer):
        return await asyncio.gather(*(found(q, resolve=resolve, limit=limit, viewer=viewer)
                                      for kind, found in resolvers().items()
                                      if t is None or kind == t))

    def merged(results, merged: dict[str, list]):
        for key, items in ((k, i) for result in results for k, i in result.items()):
            merged.setdefault(key, []).extend(items)
        return merged

    return merged(await results(q, t, resolve, limit, viewer), {})

