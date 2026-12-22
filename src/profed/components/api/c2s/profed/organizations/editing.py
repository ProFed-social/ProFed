# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from typing import NoReturn, Optional
from uuid import UUID

from fastapi import HTTPException

from profed.components.api.c2s.shared.auth import recorded_person
from profed.components.api.c2s.shared.media import pictures
from profed.core.message_bus import message_bus
from profed.countries import is_known
from profed.media.picture import Picture
from profed.models.organization import edited_profile

from . import profile


def mastodon_keys() -> tuple[str, ...]:
    return ("name", "summary", "fields")


async def published(event_type: str, organization_id: str, payload: dict, message_id: Optional[UUID] = None):
    async with message_bus().topic("organizations").publish() as publish:
        return await publish(event_type=event_type, object_id=organization_id, payload=payload, message_id=message_id)


def validated(form, keys: Optional[tuple[str, ...]] = None) -> dict:
    def refused() -> NoReturn:
        raise HTTPException(status_code=422, detail="invalid_profile")

    def checked(submitted: dict) -> dict:
        return edited_profile(submitted) if submitted else {}

    try:
        return checked({key: value for key, value in profile.submitted(form).items() if keys is None or key in keys})
    except ValueError:
        refused()


async def kept_pictures(row: dict, claims: dict, submitted: dict[str, Optional[Picture]]) -> dict[str, Optional[dict]]:
    return await pictures.stored(submitted, row["handle"], **recorded_person(claims))


async def revised(row: dict, by: str, requested: dict, images: Optional[dict[str, Optional[dict]]] = None) -> dict:
    async def scaling_finished(result: dict) -> None:
        await published("image_scaled", row["id"], result)

    changes = profile.changed(row["profile"], {**requested, **(images or {})})

    if changes:
        await published("profile_edited", row["id"], {"by": by, "profile": changes})

    pictures.scaled_later(images or {}, scaling_finished)

    return changes


def located(row: dict, requested: dict) -> dict:
    def refused() -> NoReturn:
        raise HTTPException(status_code=422, detail="unknown_country")

    def kept() -> set:
        return {location.get("country") for location in row["profile"].get("locations") or []}

    def acceptable(country: Optional[str]) -> bool:
        return country is None or is_known(country) or country in kept()

    return (requested
            if all(acceptable(location.get("country")) for location in requested.get("locations") or []) else
            refused())

