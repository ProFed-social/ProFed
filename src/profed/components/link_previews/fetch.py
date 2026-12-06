# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import hashlib
import json
import logging
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit
from bs4 import BeautifulSoup
from profed.http.client import HttpClient
from profed.identity import domain
from . import oembed, opengraph
from .markup import attribute, text_of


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


def icon_of(soup, url: str) -> str | None:
    def wanted(value):
        return value is not None and "icon" in value.lower()

    def resolved(href):
        return urljoin(url, href) if href is not None else None

    return resolved(attribute(soup.find("link", rel=wanted), "href"))


def plain_card(soup, url: str) -> dict | None:
    def described():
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

    return card(described())


def document(response) -> dict | None:
    try:
        return json.loads(response.text)
    except ValueError:
        logger.warning("oembed answer from %s is not json", response.url)
        return None


def is_markup(response) -> bool:
    return (response.headers.get("content-type", "").split(";")[0].strip().lower()
            in ("text/html", "application/xhtml+xml"))


def classify(response, card: dict | None) -> Fetched:
    if response.status_code in (404, 410):
        return Fetched("gone")

    if response.status_code == 304:
        return Fetched("unchanged")

    if not response.is_success:
        return Fetched("failed")

    return Fetched("read",
                   card=card,
                   last_modified=response.headers.get("last-modified"),
                   etag=response.headers.get("etag"),
                   content_hash=hashlib.sha256(response.content).hexdigest())


async def request(url: str, known: dict | None, wanted: str):
    return await HttpClient().get(url,
                                  headers={"Accept": wanted,
                                           "User-Agent": user_agent(),
                                           **conditional_headers(known)},
                                  raise_for_status=False)


def offered(response, url: str) -> dict | None:
    return oembed.card_from(document(response), url) if response.is_success else None


async def offered_card(endpoint: str, url: str) -> dict | None:
    return offered(await request(oembed.query(endpoint, url), None, "application/json"), url)


async def page_card(response, url: str) -> dict | None:
    async def announced(endpoint, soup):
        return ((await offered_card(endpoint, url) if endpoint is not None else None) or
                opengraph.card_from(soup, url) or
                plain_card(soup, url))

    async def chosen(soup):
        return await announced(oembed.discovered_endpoint(soup, url), soup)

    return await chosen(BeautifulSoup(response.text, "html.parser")) if is_markup(response) else None


async def perform(url: str, known: dict | None = None) -> Fetched:
    async def from_endpoint(endpoint):
        async def read(response):
            return (Fetched("read")
                    if response.status_code in (404, 410) else
                    classify(response, offered(response, url)))

        return await read(await request(oembed.query(endpoint, url), known, "application/json"))

    async def from_page():
        async def read(response):
            return classify(response, await page_card(response, url) if response.is_success else None)

        return await read(await request(url, known, accept()))

    async def chain(endpoint):
        return await (from_endpoint(endpoint) if endpoint is not None else from_page())

    try:
        return await chain(oembed.endpoint_for(url))
    except Exception as exc:
        logger.warning("could not fetch %s: %r", url, exc)
        return Fetched("failed")

