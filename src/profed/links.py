# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import re
from html import escape, unescape

from bs4 import BeautifulSoup


_PIECE = re.compile(r"<a\b[^>]*>.*?</a\s*>|<[^>]*>|[^<]+|<", re.IGNORECASE | re.DOTALL)
_URL = re.compile(r"https?://[^\s<>\"']+")
_TRAILING = re.compile(r"[.,:!?\"']+$")
_NOT_A_LINK = {"mention", "hashtag"}


def pieces(markup: str) -> list[str]:
    return _PIECE.findall(markup or "")


def text_outside_anchors(markup: str) -> list[str]:
    return [piece for piece in pieces(markup) if not piece.startswith("<")]


def outside_anchors(markup: str, replace) -> str:
    return "".join(piece if piece.startswith("<") else replace(piece) for piece in pieces(markup))


def linkified(markup: str) -> str:
    def anchored(match):
        trimmed = _TRAILING.sub("", match.group(0))
        bare = trimmed[:-1] if trimmed.endswith(")") and trimmed.count("(") < trimmed.count(")") else trimmed
        url = unescape(bare)

        return f'<a href="{escape(url, quote=True)}">{escape(url)}</a>{match.group(0)[len(bare):]}'

    return outside_anchors(markup, lambda text: _URL.sub(anchored, text))


def linked_urls(markup) -> list[str]:
    def wanted(anchor):
        return (anchor.get("href", "").startswith(("http://", "https://")) and
                not _NOT_A_LINK & set(anchor.get("class") or []))

    return (list(dict.fromkeys(str(anchor["href"])
                               for anchor in BeautifulSoup(markup, "html.parser").find_all("a")
                               if wanted(anchor)))
            if isinstance(markup, str) else
            [])


def attachments(obj) -> list:
    def ensure_list(entries):
        return entries if isinstance(entries, list) else [] if entries is None else [entries]

    return ensure_list(obj.get("attachment") if isinstance(obj, dict) else None)


def link_urls(obj) -> list:
    return list(dict.fromkeys(entry["href"]
                              for entry in attachments(obj)
                              if isinstance(entry, dict) and
                                 entry.get("type") == "Link" and
                                 isinstance(entry.get("href"), str)))


def with_link_attachments(activity):
    def added(obj, existing):
        return [{"type": "Link", "href": url}
                for url in linked_urls(obj.get("content"))
                if url not in {entry.get("href") for entry in existing if isinstance(entry, dict)}]

    def obj_and_links(obj, existing):
        return obj, existing, (added(obj, existing) if isinstance(obj, dict) else [])

    def obj_and_existing(obj):
        return obj, attachments(obj)

    def obj(activity):
        return activity.get("object") if isinstance(activity, dict) else None

    def new_activity(activity, obj, existing, new_links):
        return ({**activity, "object": {**obj, "attachment": existing + new_links}} if new_links else activity)

    return new_activity(activity, *obj_and_links(*obj_and_existing(obj(activity))))


def linkified_document(value, html_fields):
    def html_value(inner):
        return (linkified(inner)
                if isinstance(inner, str) else
                {key: html_value(v) for key, v in inner.items()}
                if isinstance(inner, dict) else
                [html_value(v) for v in inner]
                if isinstance(inner, list) else
                inner)

    if isinstance(value, list):
        return [linkified_document(v, html_fields) for v in value]
    if not isinstance(value, dict):
        return value

    html_flat, html_sub = html_fields()

    return {key: (linkified_document(v, html_sub[key])
                  if key in html_sub else
                  html_value(v)
                  if (key[:-3] if key.endswith("Map") else key) in html_flat else
                  linkified_document(v, html_fields))
            for key, v in value.items()}

