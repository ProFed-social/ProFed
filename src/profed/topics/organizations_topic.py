# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import logging
from typing import Literal, Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from profed.core.message_bus.source_key import source_key
from profed.handles import is_organization_handle
from profed.models.organization import edited_profile, refused
from profed.models.scaled_images import ScaledImage
from profed.topics.common import validate_verb


logger = logging.getLogger(__name__)


class Owner(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user: str | None = Field(default=None, min_length=1)
    organization: str | None = Field(default=None, min_length=1)

    @model_validator(mode="after")
    def exactly_one(self) -> "Owner":
        return self if (self.user is None) != (self.organization is None) else refused("needs exactly one owner")


class Recipient(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user: str = Field(min_length=1)


class Acted(BaseModel):
    model_config = ConfigDict(extra="forbid")

    by: str = Field(min_length=1)


class Founded(Acted):
    handle: str
    owner: Owner
    name: str | None = None
    public_key_pem: str = Field(min_length=1)
    private_key_pem: str = Field(min_length=1)

    @field_validator("handle")
    @classmethod
    def organization_handle(cls, handle: str) -> str:
        return handle if is_organization_handle(handle) else refused(f"{handle!r} is no organization handle")


class ProfileEdited(Acted):
    profile: dict

    @field_validator("profile")
    @classmethod
    def valid_profile(cls, profile: dict) -> dict:
        return edited_profile(profile)


class RoleChanged(Acted):
    user: str = Field(min_length=1)
    role: Literal["manager", "member"]


class TransferOffered(Acted):
    offer: str = Field(min_length=1)
    to: Recipient


class TransferClosed(Acted):
    offer: str = Field(min_length=1)


class TransferAccepted(TransferClosed):
    initiator: str = Field(min_length=1)


class AdminConfigured(BaseModel):
    model_config = ConfigDict(extra="forbid")

    admin: str = Field(min_length=1)


def payloads() -> dict[str, type[BaseModel]]:
    return {"founded": Founded,
            "profile_edited": ProfileEdited,
            "image_scaled": ScaledImage,
            "role_granted": RoleChanged,
            "role_revoked": RoleChanged,
            "transfer_offered": TransferOffered,
            "transfer_withdrawn": TransferClosed,
            "transfer_declined": TransferClosed,
            "transfer_accepted": TransferAccepted,
            "admin_configured": AdminConfigured,
            "deleted": Acted}


def validate_organizations_event(event_type: str, payload) -> Optional[dict]:
    def checked(model: type[BaseModel]) -> Optional[dict]:
        try:
            return model.model_validate(payload).model_dump(exclude_none=True)
        except ValidationError as exc:
            logger.warning(f"Ignoring malformed organizations event: {payload!r}; {exc}")
            return None

    return checked(payloads()[event_type]) if validate_verb(event_type, set(payloads()), "organizations") else None


def founding(handle: str) -> UUID:
    return source_key(f"organizations|founded|{handle}").message_id(0)


topic = {"name": "organizations", "validate": validate_organizations_event, "verbs": set(payloads())}

