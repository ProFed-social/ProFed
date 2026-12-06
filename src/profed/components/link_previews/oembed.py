# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from urllib.parse import SplitResult, parse_qsl, urlencode, urljoin, urlsplit, urlunsplit
from bs4 import BeautifulSoup
from .config import cfg
from .markup import attribute, host_of, number, under


def endpoint_for(url: str) -> str | None:
    def declared(host):
        return next((endpoint for domain, endpoint in cfg["oembed_endpoints"].items() if under(host, domain)), None)

    return declared(host_of(url))


def query(endpoint: str, url: str) -> str:
    def asked(parts: SplitResult) -> str:
        return urlunsplit(parts._replace(query=urlencode({**dict(parse_qsl(parts.query)),
                                                          "url": url,
                                                          "format": "json"})))

    return asked(urlsplit(endpoint))


def discovered_endpoint(soup, url: str) -> str | None:
    def wanted(value):
        return value is not None and value.lower() in ("application/json+oembed", "text/json+oembed")

    def found(node):
        return urljoin(url, attribute(node, "href")) if attribute(node, "href") is not None else None

    return found(soup.find("link", type=wanted))


def embedded(source: str | None, page_url: str) -> str | None:
    def wanted(name):
        return name != "feature" and not name.startswith("utm_")

    def rewritten(parts: SplitResult) -> str:
        return urlunsplit(parts._replace(netloc=cfg["embed_hosts"].get(parts.hostname or "", parts.netloc),
                                         query=urlencode([(name, value)
                                                          for name, value in parse_qsl(parts.query)
                                                          if wanted(name)])))

    def vetted(parts: SplitResult) -> str | None:
        return (rewritten(parts)
                if under(parts.hostname or "", host_of(page_url)) or under(host_of(page_url), parts.hostname or "")
                else None)

    return (vetted(urlsplit(source))
            if source is not None and source.startswith(("https://", "http://")) else
            None)


def source_of(html, page_url: str) -> str | None:
    return (embedded(attribute(BeautifulSoup(html, "html.parser").find("iframe"), "src"), page_url)
            if isinstance(html, str) else
            None)


def card_from(payload, url: str) -> dict | None:
    def kept(name):
        return payload.get(name) if isinstance(payload.get(name), str) else None

    def sized(name):
        return payload[name] if isinstance(payload.get(name), int) else number(kept(name))

    def fields():
        return {"type": kept("type") or "link",
                "title": kept("title"),
                "author_name": kept("author_name"),
                "author_url": kept("author_url"),
                "provider_name": kept("provider_name") or host_of(url),
                "provider_url": kept("provider_url"),
                "thumbnail_url": kept("thumbnail_url"),
                "thumbnail_width": sized("thumbnail_width"),
                "thumbnail_height": sized("thumbnail_height"),
                "width": sized("width"),
                "height": sized("height"),
                "html_src": source_of(payload.get("html"), url)}

    def card(found):
        return ({"version": "1.0",
                 "url": url,
                 **{name: value for name, value in found.items() if value is not None}}
                if found["title"] is not None or found["html_src"] is not None else
                None)

    return card(fields()) if isinstance(payload, dict) else None

