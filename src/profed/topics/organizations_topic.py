# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import logging
from typing import Annotated, Literal, Optional
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from profed.core.message_bus.source_key import source_key
from profed.handles import valid_segment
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


class Acted(BaseModel):
    model_config = ConfigDict(extra="forbid")

    by: str = Field(min_length=1)


def part_of_a_handle(segment: str) -> str:
    return segment if valid_segment(segment) else refused(f"{segment!r} is no part of a handle")


class Founded(Acted):
    segment: Annotated[str, AfterValidator(part_of_a_handle)]
    owner: Owner
    name: str | None = None
    public_key_pem: str = Field(min_length=1)
    private_key_pem: str = Field(min_length=1)


class Renamed(Acted):
    segment: Annotated[str, AfterValidator(part_of_a_handle)]
    parent: str | None = Field(default=None, min_length=1)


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
    to: Owner


class TransferClosed(Acted):
    offer: str = Field(min_length=1)


class TransferAccepted(TransferClosed):
    initiator: str = Field(min_length=1)
    to: Owner
    segment: Annotated[str, AfterValidator(part_of_a_handle)] | None = None

    @model_validator(mode="after")
    def named_in_its_new_place(self) -> "TransferAccepted":
        return (self if self.segment is not None or self.to.organization is None else
                refused("needs a name in the organization that takes it in"))


class AdminConfigured(BaseModel):
    model_config = ConfigDict(extra="forbid")

    admin: str = Field(min_length=1)


def payloads() -> dict[str, type[BaseModel]]:
    return {"founded": Founded,
            "renamed": Renamed,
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


def naming(segment: str, parent: Optional[str] = None, claims: int = 0) -> UUID:
    return source_key(f"organizations|named|{parent or ''}|{segment}").message_id(claims)


topic = {"name": "organizations", "validate": validate_organizations_event, "verbs": set(payloads())}

