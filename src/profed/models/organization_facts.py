# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from typing import Any, Optional

from pydantic import BaseModel, Field

from .activity_pub.organization import address_terms
from .organization import Location


class Industry(BaseModel):
    code: str
    scheme: str | None = None
    name: str | None = None


class Related(BaseModel):
    uri: str
    id: str | None = None
    acct: str | None = None
    username: str | None = None
    display_name: str | None = None
    avatar: str | None = None
    url: str | None = None


class OrganizationFacts(BaseModel):
    slogan: str | None = None
    industry: Industry | None = None
    size: str | None = None
    kind: str | None = None
    founded: int | None = None
    specialities: list[str] = Field(default_factory=list)
    languages: list[str] = Field(default_factory=list)
    locations: list[Location] = Field(default_factory=list)
    parent: Related | None = None
    children: list[Related] = Field(default_factory=list)


def text(value: Any) -> Optional[str]:
    return value.strip() if isinstance(value, str) and value.strip() else None


def items(value: Any) -> list:
    return value if isinstance(value, list) else [] if value is None else [value]


def texts(value: Any) -> list[str]:
    return [entry for entry in map(text, items(value)) if entry is not None]


def number(value: Any) -> Optional[int]:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def iri(value: Any) -> Optional[str]:
    candidate = value.get("id") if isinstance(value, dict) else value
    return candidate if isinstance(candidate, str) and candidate.startswith(("https://", "http://")) else None


def related(value: Any) -> Optional[Related]:
    found = iri(value)
    return Related(uri=found) if found is not None else None


def size_of(quantity: Any) -> Optional[str]:
    def ranged(low: Optional[int], high: Optional[int]) -> Optional[str]:
        return (None if low is None else
                f"{low}+" if high is None else
                str(low) if low == high else
                f"{low}-{high}")

    return (ranged(number(quantity.get("minValue")), number(quantity.get("maxValue")))
            if isinstance(quantity, dict) else
            None)


def founded_of(date: Any) -> Optional[int]:
    def year_of(year: str) -> Optional[int]:
        return int(year) if len(year) == 4 and year.isdigit() else None

    return year_of(str(date)[:4] if isinstance(date, str) or number(date) is not None else "")


def industry_of(industry: Any) -> Optional[Industry]:
    return (Industry(code=text(industry.get("code")) or "",
                     scheme=text(industry.get("scheme")),
                     name=text(industry.get("name")))
            if isinstance(industry, dict) and text(industry.get("code")) else
            None)


def location_of(place: dict, headquarters: bool) -> Location:
    def located(address: dict) -> Location:
        return Location(name=text(place.get("name")),
                        **{key: text(address.get(term)) for key, term in address_terms()},
                        headquarters=headquarters)

    return located(place["address"] if isinstance(place.get("address"), dict) else {})


def locations_of(actor: dict) -> list[Location]:
    def listed(places: list[dict], headquarters: Optional[dict], first: Optional[int]) -> list[Location]:
        return [*(location_of(place, index == first) for index, place in enumerate(places)),
                *([location_of({"address": headquarters}, True)] if headquarters is not None and first is None else [])]

    def marked(places: list[dict], headquarters: Optional[dict]) -> list[Location]:
        return listed(places,
                      headquarters,
                      next((index
                            for index, place in enumerate(places)
                            if headquarters is not None and place.get("address") == headquarters),
                           None))

    return marked([place for place in items(actor.get("location")) if isinstance(place, dict)],
                  actor["address"] if isinstance(actor.get("address"), dict) else None)


def facts_of(actor: dict) -> Optional[OrganizationFacts]:
    return (OrganizationFacts(slogan=text(actor.get("slogan")),
                              industry=industry_of(actor.get("industry")),
                              size=size_of(actor.get("numberOfEmployees")),
                              kind=text(actor.get("classification")),
                              founded=founded_of(actor.get("foundingDate")),
                              specialities=texts(actor.get("knowsAbout")),
                              languages=texts(actor.get("knowsLanguage")),
                              locations=locations_of(actor),
                              parent=related(actor.get("parentOrganization")),
                              children=[found for found in map(related, items(actor.get("subOrganization"))) if found])
            if actor.get("type") == "Organization" else
            None)

