# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from urllib.parse import urlsplit
from bs4 import Tag


def attribute(node, name: str) -> str | None:
    value = node.get(name) if isinstance(node, Tag) else None

    return str(value).strip() or None if value is not None else None


def text_of(node) -> str | None:
    return " ".join(node.get_text().split()) or None if isinstance(node, Tag) else None


def number(value: str | None) -> int | None:
    def parsed(text):
        return int(text) if text.isdigit() else None

    return parsed(value) if value is not None else None


def host_of(url: str) -> str:
    return (urlsplit(url).hostname or "").lower()


def under(host: str, domain: str) -> bool:
    return host == domain or host.endswith(f".{domain}")

