# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime, timedelta, timezone
from typing import NoReturn, Optional
from uuid import UUID

from fastapi import HTTPException

from profed.components.api.c2s.shared.organizations import names
from profed.components.api.config import cfg
from profed.handles import moderation_handle, organization_handle, valid_segment
from profed.topics.organizations_topic import naming


def lock_days() -> float:
    return cfg["organization_name_lock_days"]


def refused(status_code: int, detail) -> NoReturn:
    raise HTTPException(status_code=status_code, detail=detail)


def handle_for(segment: str, parent: Optional[dict]) -> str:
    def permitted(handle: str) -> str:
        return handle if handle != moderation_handle() else refused(422, "reserved_name")

    return (permitted(organization_handle(segment, parent["handle"] if parent is not None else None))
            if valid_segment(segment) else
            refused(422, "invalid_name"))


async def claim_on(segment: str, parent: Optional[str]) -> UUID:
    def checked(claims: int, released_at: Optional[datetime]) -> UUID:
        def unlocked(at: datetime) -> UUID:
            return (naming(segment, parent, claims)
                    if at <= datetime.now(timezone.utc) else
                    refused(409, {"error": "name_locked", "until": at.isoformat()}))

        return unlocked(released_at + timedelta(days=lock_days())) if released_at else refused(409, "name_taken")

    def available(claim: Optional[dict]) -> UUID:
        return naming(segment, parent) if claim is None else checked(claim["claims"], claim["released_at"])

    return available(await (await names.storage()).claim(parent, segment))

