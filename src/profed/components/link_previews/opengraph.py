# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from urllib.parse import urljoin
from .markup import attribute, host_of, icon_of, number
from .oembed import embedded


def tag(soup, name: str) -> str | None:
    def declared(node):
        return attribute(node, "content")

    return (declared(soup.find("meta", property=f"og:{name}")) or
            declared(soup.find("meta", attrs={"name": f"og:{name}"})))


def player(soup, url: str) -> str | None:
    return (embedded(tag(soup, "video"), url)
            if (tag(soup, "video:type") or "").startswith("text/html") else
            None)


def movie(soup) -> dict:
    def file_type():
        return None if (tag(soup, "video:type") or "text/html").startswith("text/html") else tag(soup, "video:type")

    def declared(kind, source):
        return {"video_url": source, "video_type": kind} if kind is not None and source is not None else {}

    return declared(file_type(), tag(soup, "video"))


def card_from(soup, url: str) -> dict | None:
    def absolute(value):
        return urljoin(url, value) if value is not None else None

    def kind(found):
        return "video" if found.get("html_src") or found.get("video_url") else "link"

    def fields():
        return {"title": tag(soup, "title"),
                "description": tag(soup, "description"),
                "provider_name": tag(soup, "site_name") or host_of(url),
                "canonical_url": tag(soup, "url"),
                "thumbnail_url": absolute(tag(soup, "image")),
                "icon_url": icon_of(soup, url),
                "thumbnail_width": number(tag(soup, "image:width")),
                "thumbnail_height": number(tag(soup, "image:height")),
                "html_src": player(soup, url),
                "width": number(tag(soup, "video:width")),
                "height": number(tag(soup, "video:height")),
                **movie(soup)}

    def card(found):
        return ({"version": "1.0",
                 "url": url,
                 "type": kind(found),
                 **{name: value for name, value in found.items() if value is not None}}
                if found["title"] is not None or found["description"] is not None else
                None)

    return card(fields())

