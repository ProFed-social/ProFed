# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import re
from typing import Iterable, Optional

from profed.components.client.templating import is_picture, plain, profile_href
from profed.contacts import classified


def present(entries: dict) -> dict:
    return {key: value for key, value in entries.items() if value is not None and value != "" and value != []}


def unique(names: Iterable[Optional[str]]) -> list[str]:
    return list(dict.fromkeys(name for name in names if name))


def name_of(account: dict) -> Optional[str]:
    return account.get("display_name") or account.get("username")


def links_of(account: dict) -> list[str]:
    return [field["value"]
            for field in account.get("fields") or []
            if str(field.get("value") or "").startswith(("https://", "http://")) and field.get("state") != "gone"]


def contacts_of(account: dict, kind: str) -> Optional[str | list[str]]:
    def shortened(values: list[str]) -> Optional[str | list[str]]:
        return values if len(values) > 1 else next(iter(values), None)

    def read() -> Iterable[str]:
        return (contact.text
                for contact in (classified(field.get("name") or "", field.get("value") or "")
                                for field in account.get("fields") or [])
                if contact.kind == kind)

    return shortened(unique(read()))


def described(kind: str, account: dict, picture: str, **entries) -> dict:
    return present({"@context": "https://schema.org",
                    "@type": kind,
                    "name": name_of(account),
                    "url": account.get("url"),
                    picture: account.get("avatar") if is_picture(account.get("avatar")) else None,
                    "description": plain(account.get("note")),
                    "email": contacts_of(account, "email"),
                    "telephone": contacts_of(account, "tel"),
                    "faxNumber": contacts_of(account, "fax"),
                    **entries,
                    "sameAs": links_of(account)})


def employees(size: Optional[str]) -> Optional[dict]:
    def shaped(found: Optional[re.Match]) -> Optional[dict]:
        return (None if found is None else
                {"@type": "QuantitativeValue", "minValue": int(found[1])} if found[3] else
                {"@type": "QuantitativeValue", "minValue": int(found[1]), "maxValue": int(found[2] or found[1])})

    return shaped(re.fullmatch(r"([0-9]+)(?:-([0-9]+)|(\+))?", size or ""))


def postal(place: dict) -> Optional[dict]:
    def filled(address: dict) -> Optional[dict]:
        return {"@type": "PostalAddress", **address} if address else None

    return filled(present({"streetAddress": place.get("street"),
                           "postalCode": place.get("postal_code"),
                           "addressLocality": place.get("locality"),
                           "addressRegion": place.get("region"),
                           "addressCountry": place.get("country")}))


def located(place: dict) -> dict:
    return present({"@type": "Place", "name": place.get("name"), "address": postal(place)})


def headquarters_of(places: list[dict]) -> Optional[dict]:
    return next((postal(place) for place in places if place.get("headquarters")), None)


def related(organization: Optional[dict]) -> Optional[dict]:
    return ({"@type": "Organization",
             "name": name_of(organization),
             "url": organization.get("url") or profile_href(organization)}
            if organization else
            None)


def organization_data(account: dict, facts: dict) -> dict:
    return described("Organization",
                     account,
                     "logo",
                     slogan=facts.get("slogan"),
                     foundingDate=str(facts["founded"]) if facts.get("founded") else None,
                     numberOfEmployees=employees(facts.get("size")),
                     knowsAbout=facts.get("specialities"),
                     knowsLanguage=facts.get("languages"),
                     address=headquarters_of(facts.get("locations") or []),
                     location=[located(place) for place in facts.get("locations") or []],
                     parentOrganization=related(facts.get("parent")),
                     subOrganization=[related(child) for child in facts.get("children") or []])


def person_data(account: dict, resume: dict) -> dict:
    return described("Person",
                     account,
                     "image",
                     knowsAbout=unique(skill.get("name") for skill in resume.get("skills") or []),
                     alumniOf=[{"@type": "EducationalOrganization", "name": name}
                               for name in unique(entry.get("organization")
                                                  for entry in resume.get("education") or [])],
                     worksFor=[{"@type": "Organization", "name": name}
                               for name in unique(job.get("organization")
                                                  for job in resume.get("experience") or []
                                                  if not job.get("end"))])


def linked_data(account: dict) -> dict:
    return (organization_data(account, account["organization"])
            if account.get("organization") else
            person_data(account, account.get("resume") or {}))

