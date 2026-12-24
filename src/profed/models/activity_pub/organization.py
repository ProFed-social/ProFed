# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from typing import ClassVar, Optional

from profed.identity import actor_url_from_username, profile_url_from_username
from profed.industries import titles
from profed.models.user_profile import MediaReference

from .actor import Actor
from .person import image_object, property_values


def address_terms() -> tuple[tuple[str, str], ...]:
    return (("street", "streetAddress"),
            ("postal_code", "postalCode"),
            ("locality", "addressLocality"),
            ("region", "addressRegion"),
            ("country", "addressCountry"))


def postal_address(location: dict) -> dict:
    return {"type": "PostalAddress", **{term: location[key] for key, term in address_terms() if location.get(key)}}


def place(location: dict) -> dict:
    return {"type": "Place",
            **({"name": location["name"]} if location.get("name") else {}),
            "address": postal_address(location)}


def employees(size: Optional[str]) -> Optional[dict]:
    def bounded(low: str, high: str) -> dict:
        return {"type": "QuantitativeValue", "minValue": int(low), "maxValue": int(high)}

    return (None if size is None else
            {"type": "QuantitativeValue", "minValue": int(size.rstrip("+"))} if size.endswith("+") else
            bounded(*size.split("-")) if "-" in size else
            bounded(size, size))


def industry_of(code: Optional[str]) -> Optional[dict]:
    return {"code": code, "scheme": "ISIC Rev. 5", "name": titles()[code]} if code in titles() else None


def related(organization_id: str) -> dict:
    return {"type": "Organization", "id": actor_url_from_username(organization_id)}


def picture(reference: Optional[dict], variant: str) -> Optional[dict]:
    return image_object(MediaReference.model_validate(reference), variant) if reference else None


def headquarters_of(locations: list[dict]) -> Optional[dict]:
    headquarters = next((location for location in locations if location.get("headquarters")), None)
    return postal_address(headquarters) if headquarters is not None else None


class Organization(Actor):
    _base_context: ClassVar[list[str | dict[str, str]]] = \
            ["https://www.w3.org/ns/activitystreams",
             {"profed": "https://profed.social/ns#",
              "industry": "profed:industry",
              "code": "profed:code",
              "scheme": "profed:scheme"},
             {"schema": "http://schema.org#",
              "PropertyValue": "schema:PropertyValue",
              "value": "schema:value",
              "slogan": "schema:slogan",
              "numberOfEmployees": "schema:numberOfEmployees",
              "QuantitativeValue": "schema:QuantitativeValue",
              "minValue": "schema:minValue",
              "maxValue": "schema:maxValue",
              "foundingDate": "schema:foundingDate",
              "knowsAbout": "schema:knowsAbout",
              "knowsLanguage": "schema:knowsLanguage",
              "address": "schema:address",
              "PostalAddress": "schema:PostalAddress",
              "streetAddress": "schema:streetAddress",
              "postalCode": "schema:postalCode",
              "addressLocality": "schema:addressLocality",
              "addressRegion": "schema:addressRegion",
              "addressCountry": "schema:addressCountry",
              "parentOrganization": "schema:parentOrganization",
              "subOrganization": "schema:subOrganization"},
             {"org": "http://www.w3.org/ns/org#",
              "classification": "org:classification"}]

    type: str = "Organization"
    url: str | None = None
    name: str | None = None
    summary: str | None = None
    icon: dict | None = None
    image: dict | None = None
    inbox: str
    outbox: str
    followers: str | None = None
    attachment: list[dict] | None = None
    publicKey: dict | None = None
    published: str | None = None
    slogan: str | None = None
    industry: dict | None = None
    numberOfEmployees: dict | None = None
    classification: str | None = None
    foundingDate: str | None = None
    knowsAbout: list[str] | None = None
    knowsLanguage: list[str] | None = None
    address: dict | None = None
    location: list[dict] | None = None
    parentOrganization: dict | None = None
    subOrganization: list[dict] | None = None

    @classmethod
    def from_profile(cls,
                     organization_id: str,
                     handle: str,
                     profile: dict,
                     public_key_pem: Optional[str],
                     published: Optional[str],
                     parent: Optional[str] = None,
                     children: tuple[str, ...] = ()) -> "Organization":
        actor_url = actor_url_from_username(organization_id)
        locations = profile.get("locations") or []
        return cls(id=actor_url,
                   url=profile_url_from_username(handle),
                   preferredUsername=handle,
                   name=profile.get("name"),
                   summary=profile.get("summary"),
                   icon=picture(profile.get("avatar"), "large"),
                   image=picture(profile.get("header"), "wide"),
                   attachment=property_values(profile.get("fields") or []) or None,
                   inbox=f"{actor_url}/inbox",
                   outbox=f"{actor_url}/outbox",
                   followers=f"{actor_url}/followers",
                   publicKey=(None
                              if public_key_pem is None else
                              {"id": f"{actor_url}#main-key",
                               "type": "Key",
                               "owner": actor_url,
                               "publicKeyPem": public_key_pem}),
                   published=published,
                   slogan=profile.get("slogan"),
                   industry=industry_of(profile.get("industry")),
                   numberOfEmployees=employees(profile.get("size")),
                   classification=profile.get("kind"),
                   foundingDate=f"{profile['founded']:04d}" if profile.get("founded") else None,
                   knowsAbout=profile.get("specialities") or None,
                   knowsLanguage=profile.get("languages") or None,
                   address=headquarters_of(locations),
                   location=[place(location) for location in locations] or None,
                   parentOrganization=related(parent) if parent else None,
                   subOrganization=[related(child) for child in children] or None)

