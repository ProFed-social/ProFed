# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from fastapi import APIRouter, Path

from profed.components.api.http import ActivityPubJSONResponse, not_found_if_none
from profed.components.api.s2s.actor.service import resolve_actor
from profed.models.activity_pub import Organization, Person

router = APIRouter()


@router.api_route("/actors/{username}",
                  methods=["GET", "HEAD"],
                  response_model=Person | Organization,
                  response_class=ActivityPubJSONResponse)
async def actor(username: str = Path(pattern=r"^[a-zA-Z0-9_.-]+$")):
    return not_found_if_none(await resolve_actor(username))

