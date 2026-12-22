# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from typing import Annotated, Literal, NoReturn

from pydantic import BaseModel, ConfigDict, Field, field_validator

from profed.industries import is_known
from profed.languages import is_supported

from .user_profile import MediaReference


def refused(reason: str) -> NoReturn:
    raise ValueError(reason)


class ProfileField(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1)
    value: str = Field(min_length=1)


class Location(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = None
    street: str | None = None
    postal_code: str | None = None
    locality: str | None = None
    region: str | None = None
    country: str | None = None
    headquarters: bool = False


class OrganizationProfile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = None
    summary: str | None = None
    slogan: str | None = None
    fields: list[ProfileField] = Field(default_factory=list)
    industry: str | None = None
    size: Literal["1",
                  "2-10",
                  "11-50",
                  "51-200",
                  "201-500",
                  "501-1000",
                  "1001-5000",
                  "5001-10000",
                  "10001+"] | None = None
    kind: Literal["public_company",
                  "privately_held",
                  "self_employed",
                  "partnership",
                  "nonprofit",
                  "government_agency",
                  "educational",
                  "department",
                  "brand"] | None = None
    founded: int | None = Field(default=None, ge=1, le=9999)
    specialities: list[Annotated[str, Field(min_length=1)]] = Field(default_factory=list)
    locations: list[Location] = Field(default_factory=list)
    languages: list[str] = Field(default_factory=list)
    credit_members: bool = True
    avatar: MediaReference | None = None
    header: MediaReference | None = None

    @field_validator("industry")
    @classmethod
    def known_industry(cls, code: str | None) -> str | None:
        return code if code is None or is_known(code) else refused(f"unknown industry {code!r}")

    @field_validator("languages")
    @classmethod
    def supported_languages(cls, languages: list[str]) -> list[str]:
        return (languages
                if all(is_supported(language) for language in languages) else
                refused(f"unsupported language in {languages!r}"))

    @field_validator("locations")
    @classmethod
    def one_headquarters(cls, locations: list[Location]) -> list[Location]:
        return (locations
                if sum(location.headquarters for location in locations) <= 1 else
                refused("more than one headquarters"))


def edited_profile(changes: dict) -> dict:
    return (OrganizationProfile.model_validate(changes).model_dump(include=set(changes))
            if changes else
            refused("nothing changed"))


def credits_members(profile: dict) -> bool:
    return profile.get("credit_members") is not False

