# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from typing import Annotated

from fastapi import APIRouter, Depends

from profed.components.api.c2s.shared.auth import acting_url, current_user
from profed.components.api.c2s.shared.statuses import as_objects


router = APIRouter()


async def init(config: dict) -> None:
    return None


@router.get("/reactions/history")
async def history(claims: Annotated[dict, Depends(current_user)]) -> dict:
    store = await as_objects.storage()

    return {"counts": await store.reaction_counts_of(acting_url(claims)),
            "last_toned": await store.last_toned_reaction_of(acting_url(claims))}

