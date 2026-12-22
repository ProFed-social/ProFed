# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import re

from profed.core.media_storage import media_storage
from profed.markup import html_of, markdown_of
from profed.models.organization import OrganizationProfile


def submitted(form) -> dict:
    def text(name: str) -> str:
        return str(form[name]).replace("\r\n", "\n").strip()

    def optional(name: str) -> str | None:
        return text(name) or None

    def markup(name: str) -> str | None:
        return html_of(text(name)) or None

    def year(name: str) -> int | None:
        return int(text(name)) if text(name) else None

    def lines(name: str) -> list[str]:
        return [line.strip() for line in text(name).splitlines() if line.strip()]

    def switch(name: str) -> bool:
        return text(name).lower() in ("true", "1", "on", "yes")

    def codes(name: str) -> list[str]:
        return [code.strip() for code in text(name).split(",") if code.strip()]

    def indexed(name: str) -> list[dict]:
        def grouped(parts: list[tuple[int, str, str]]) -> list[dict]:
            return [{key: value for index, key, value in parts if index == wanted}
                    for wanted in sorted({part[0] for part in parts})]

        return grouped([(int(match.group(1)), match.group(2), str(value).strip())
                        for key, value in form.multi_items()
                        if (match := re.fullmatch(rf"{name}\[(\d+)\]\[(\w+)\]", key))])

    def pairs(name: str) -> list[dict]:
        return [{"name": group["name"], "value": group["value"]}
                for group in indexed(name)
                if group.get("name") and group.get("value")]

    def places(name: str) -> list[dict]:
        def place(group: dict) -> dict:
            return {**{key: group.get(key) or None
                       for key in ("name", "street", "postal_code", "locality", "region", "country")},
                    "headquarters": group.get("headquarters", "").lower() in ("true", "1", "on", "yes")}

        return [place(group)
                for group in indexed(name)
                if any(value for key, value in group.items() if key != "headquarters")]

    def present(name: str) -> bool:
        return name in form or any(key.startswith(f"{name}[") for key in form.keys())

    return {key: read(name)
            for name, key, read in (("display_name", "name", optional),
                                    ("note", "summary", markup),
                                    ("slogan", "slogan", optional),
                                    ("fields_attributes", "fields", pairs),
                                    ("industry", "industry", optional),
                                    ("size", "size", optional),
                                    ("kind", "kind", optional),
                                    ("founded", "founded", year),
                                    ("specialities", "specialities", lines),
                                    ("locations", "locations", places),
                                    ("languages", "languages", codes),
                                    ("credit_members", "credit_members", switch))
            if present(name)}


def complete(profile: dict) -> dict:
    return OrganizationProfile.model_validate(profile).model_dump()


def changed(current: dict, changes: dict) -> dict:
    def differing(whole: dict) -> dict:
        return {key: value for key, value in changes.items() if whole[key] != value}

    return differing(complete(current))


def shown(profile: dict) -> dict:
    def address(reference: dict | None, variant: str) -> str | None:
        return (media_storage().url_for(reference["media_id"], variant if variant in reference["variants"] else None)
                if reference is not None else
                None)

    def noted(whole: dict) -> dict:
        return {**whole,
                "note": markdown_of(whole["summary"] or ""),
                "avatar": address(whole["avatar"], "large"),
                "header": address(whole["header"], "wide")}

    return noted(complete(profile))

