# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from urllib.parse import urljoin, urlsplit
from bs4 import Tag


def attribute(node, name: str) -> str | None:
    value = node.get(name) if isinstance(node, Tag) else None

    return str(value).strip() or None if value is not None else None


def text_of(node) -> str | None:
    return " ".join(node.get_text().split()) or None if isinstance(node, Tag) else None


def icon_of(soup, url: str) -> str | None:
    def wanted(value):
        return value is not None and "icon" in value.lower()

    def resolved(href):
        return urljoin(url, href) if href is not None else None

    return resolved(attribute(soup.find("link", rel=wanted), "href"))


def number(value: str | None) -> int | None:
    def parsed(text):
        return int(text) if text.isdigit() else None

    return parsed(value) if value is not None else None


def host_of(url: str) -> str:
    return (urlsplit(url).hostname or "").lower()


def under(host: str, domain: str) -> bool:
    return host == domain or host.endswith(f".{domain}")

