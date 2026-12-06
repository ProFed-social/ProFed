# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import hashlib
import logging
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit
from bs4 import BeautifulSoup, Tag
from profed.http.client import HttpClient
from profed.identity import domain


logger = logging.getLogger(__name__)


@dataclass
class Fetched:
    state: str
    card: dict | None = None
    last_modified: str | None = None
    etag: str | None = None
    content_hash: str | None = None


def accept() -> str:
    return "text/html,application/xhtml+xml"


def user_agent() -> str:
    return f"ProFed link preview (+https://{domain()}/)"


def conditional_headers(known: dict | None) -> dict:
    return {name: value
            for name, value in (("If-None-Match", (known or {}).get("etag")),
                                ("If-Modified-Since", (known or {}).get("last_modified")))
            if value}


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


def card_of(markup: str, url: str) -> dict | None:
    def described(soup):
        return {"title": text_of(soup.title),
                "description": attribute(soup.find("meta", attrs={"name": "description"}), "content"),
                "icon_url": icon_of(soup, url)}

    def card(fields):
        return ({"version": "1.0",
                 "type": "link",
                 "url": url,
                 "provider_name": urlsplit(url).hostname,
                 **{name: value for name, value in fields.items() if value is not None}}
                if fields["title"] is not None or fields["description"] is not None else
                None)

    return card(described(BeautifulSoup(markup, "html.parser")))


def is_markup(response) -> bool:
    return (response.headers.get("content-type", "").split(";")[0].strip().lower()
            in ("text/html", "application/xhtml+xml"))


def classify(response) -> Fetched:
    if response.status_code in (404, 410):
        return Fetched("gone")

    if response.status_code == 304:
        return Fetched("unchanged")

    if not response.is_success:
        return Fetched("failed")

    return Fetched("read",
                   card=card_of(response.text, str(response.url)) if is_markup(response) else None,
                   last_modified=response.headers.get("last-modified"),
                   etag=response.headers.get("etag"),
                   content_hash=hashlib.sha256(response.content).hexdigest())


async def perform(url: str, known: dict | None = None) -> Fetched:
    try:
        return classify(await HttpClient().get(url,
                                               headers={"Accept": accept(),
                                                        "User-Agent": user_agent(),
                                                        **conditional_headers(known)},
                                               raise_for_status=False))
    except Exception as exc:
        logger.warning("could not fetch %s: %r", url, exc)
        return Fetched("failed")
