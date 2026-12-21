# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from typing import Optional


def readers() -> frozenset[str]:
    return frozenset({"profed"})


def reads_attribution(software: Optional[str]) -> bool:
    return (software or "").lower() in readers()


def first_attributed(document: dict) -> dict:
    return {**document, "attributedTo": document["attributedTo"][0]} if listed(document) else document


def listed(document: dict) -> bool:
    return isinstance(document.get("attributedTo"), list) and bool(document["attributedTo"])


def carries_attribution(document: dict) -> bool:
    return listed(document) or (isinstance(document.get("object"), dict) and listed(document["object"]))


def narrowed(document: dict, software: Optional[str]) -> dict:
    return (document
            if reads_attribution(software) else
            {**first_attributed(document), "object": first_attributed(document["object"])}
            if isinstance(document.get("object"), dict) else
            first_attributed(document))

