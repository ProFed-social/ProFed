# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import json
import re
from typing import Callable, NoReturn, Optional
from uuid import UUID

from fastapi import HTTPException

from profed.core.message_bus.source_key import source_key
from profed.http.signatures import generate_key_pair
from profed.markup import html_of
from profed.models import Resume
from profed.models.mastodon import Account


def switches() -> tuple[str, ...]:
    return ("locked", "bot", "discoverable")


def resume_in(convert: Callable[[str], str], resume: dict) -> dict:
    return {**resume,
            **{section: [({**entry, "description": convert(entry["description"])}
                          if entry.get("description") else
                          entry)
                         for entry in resume[section]]
               for section in ("experience", "education", "projects")
               if section in resume}}


def normalized(resume: dict) -> dict:
    return {section: [{key: value for key, value in entry.items() if value not in ("", [], None)}
                      for entry in entries]
            for section, entries in Resume.model_validate(resume).model_dump(include={"experience",
                                                                                      "education",
                                                                                      "skills",
                                                                                      "projects",
                                                                                      "references"}).items()}


def submitted(form, username: str) -> dict:
    def refused() -> NoReturn:
        raise HTTPException(status_code=422, detail="invalid_resume")

    def resume(text: str) -> dict:
        try:
            return normalized(json.loads(text))
        except ValueError:
            refused()

    def field_index(key: str) -> Optional[int]:
        return (int(match.group(1))
                if (match := re.fullmatch(r"fields_attributes\[(\d+)\]\[(?:name|value)\]", key)) else
                None)

    def fields() -> list[dict]:
        def part(index: int, name: str) -> str:
            return str(form.get(f"fields_attributes[{index}][{name}]", "")).strip()

        return [{"name": part(index, "name"), "value": part(index, "value")}
                for index in sorted({index for index in map(field_index, form.keys()) if index is not None})
                if part(index, "name") and part(index, "value")]

    return {**({"display_name": str(form["display_name"]).strip() or username} if "display_name" in form else {}),
            **({"note": str(form["note"]).strip()} if "note" in form else {}),
            **({"fields": fields()} if any(field_index(key) is not None for key in form.keys()) else {}),
            **{switch: str(form[switch]).strip().lower() in ("true", "1", "on", "yes")
               for switch in switches()
               if switch in form},
            **({"profed_resume": resume(str(form["profed_resume"]))} if "profed_resume" in form else {})}


def recorded(account: Account) -> dict:
    return {"display_name": account.display_name,
            "note": (account.source or {}).get("note", ""),
            "fields": (account.source or {}).get("fields", []),
            "locked": account.locked,
            "bot": account.bot,
            "discoverable": account.discoverable,
            "profed_resume": (account.source or {}).get("profed_resume")}


def events(edited: dict, account: Optional[Account], username: str) -> list[tuple[str, dict]]:
    def rendered(key: str, value):
        return (html_of(value) if key == "note" else
                resume_in(html_of, value) if key == "profed_resume" and value is not None else
                value)

    def written(changes: dict) -> dict:
        return {**({"name": None if changes["display_name"] == username else changes["display_name"]}
                   if "display_name" in changes else
                   {}),
                **({"summary": html_of(changes["note"]) or None} if "note" in changes else {}),
                **({"fields": changes["fields"]} if "fields" in changes else {}),
                **{switch: changes[switch] for switch in switches() if switch in changes},
                **({"resume": resume_in(html_of, changes["profed_resume"])} if "profed_resume" in changes else {})}

    def edits(payload: dict) -> list[tuple[str, dict]]:
        def profile_part() -> dict:
            return {key: value for key, value in payload.items() if key != "resume"}

        return (([("profile_edited", profile_part())] if profile_part() else []) +
                ([("cv_changed", {"resume": payload["resume"]})] if "resume" in payload else []))

    return ([("created", {**written(edited),
                          **dict(zip(("public_key_pem", "private_key_pem"), generate_key_pair()))})]
            if account is None else
            edits(written({key: value
                           for key, value in edited.items()
                           if rendered(key, value) != rendered(key, recorded(account).get(key))})))


def with_pictures(edits: list[tuple[str, dict]],
                  references: dict[str, Optional[dict]],
                  account: Optional[Account]) -> list[tuple[str, dict]]:
    def differs(kind: str, reference: Optional[dict]) -> bool:
        return reference is not None or getattr(account, kind) is not None

    return ([(verb, {**payload, **{kind: reference for kind, reference in references.items() if reference is not None}})
             for verb, payload in edits]
            if account is None else
            [*edits,
             *((f"{kind}_changed", reference or {})
               for kind, reference in references.items()
               if differs(kind, reference))])


def creation(username: str) -> UUID:
    return source_key(f"users|created|{username}").message_id(0)


def answered(account: Account, edited: dict, preferences: dict) -> Account:
    def verified_at(field: dict):
        return next((known.get("verified_at")
                     for known in account.fields
                     if (known.get("name"), known.get("value")) == (field["name"], field["value"])),
                    None)

    return account.model_copy(update={**({"display_name": edited["display_name"]} if "display_name" in edited else {}),
                                      **({"note": html_of(edited["note"])} if "note" in edited else {}),
                                      **({"fields": [{**field, "verified_at": verified_at(field)}
                                                     for field in edited["fields"]]}
                                         if "fields" in edited else
                                         {}),
                                      **{switch: edited[switch] for switch in switches() if switch in edited},
                                      **({"resume": Resume.model_validate(resume_in(html_of, edited["profed_resume"]))}
                                         if "profed_resume" in edited else
                                         {}),
                                      "source": {**(account.source or {}),
                                                 **preferences,
                                                 **{key: edited[key]
                                                    for key in ("note", "fields", "profed_resume")
                                                    if key in edited}}})

