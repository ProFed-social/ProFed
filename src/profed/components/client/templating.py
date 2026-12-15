# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import re
from datetime import datetime, timezone
from email.utils import format_datetime
from pathlib import Path
from typing import Optional
from jinja2 import ChoiceLoader, Environment, FileSystemLoader, select_autoescape
from markupsafe import escape

from profed.components.client.media import media_rows
from profed.core.config import config
from profed.identity import domain
from profed.languages import supported
from profed.sanitize import sanitize_html, strip_tags
from profed import emoji


STANDARD_TEMPLATES = Path(__file__).parent / "templates"

BREAKS = re.compile(r"<br\s*/?>|</p\s*>", re.IGNORECASE)

_instance = None


def build_loader(standard_dir, theme_dir):
    return ChoiceLoader([FileSystemLoader(str(d))
                         for d in ([theme_dir, standard_dir]
                                   if theme_dir else
                                   [standard_dir])])


def rfc822(timestamp: str) -> str:
    try:
        return format_datetime(datetime.fromisoformat(timestamp))
    except (TypeError, ValueError):
        return ""


_RELATIVE_STEPS = ((60, "a minute", "minutes", 1),
                   (24, "an hour", "hours", 60),
                   (7, "a day", "days", 1440),
                   (4, "a week", "weeks", 10080),
                   (12, "a month", "months", 43200))


def _parsed(timestamp: str):
    try:
        parsed = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
    except (AttributeError, TypeError, ValueError):
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _phrase(count: int, singular: str, plural: str) -> str:
    return f"{singular} ago" if count == 1 else f"{count} {plural} ago"


def relative_time(timestamp: str, now=None) -> str:
    parsed = _parsed(timestamp)
    if parsed is None:
        return ""

    minutes = int(((now or datetime.now(timezone.utc)) - parsed).total_seconds() // 60)
    if minutes < 1:
        return "just now"

    for limit, singular, plural, factor in _RELATIVE_STEPS:
        if minutes // factor < limit:
            return _phrase(minutes // factor, singular, plural)

    return _phrase(minutes // 525600, "a year", "years")


def local_minutes(timestamp: str) -> str:
    parsed = _parsed(timestamp)
    return parsed.strftime("%Y-%m-%d %H:%M") if parsed else ""


def profile_href(account) -> str:
    acct = (account or {}).get("acct")
    return f"https://{domain()}/@{acct}" if acct else (account or {}).get("url", "")


def status_href(status) -> str:
    id = (status or {}).get("id")
    return f"https://{domain()}/statuses/{id}" if id else (status or {}).get("url", "")


def focus_href(status) -> str:
    id = (status or {}).get("id")
    return f"{status_href(status)}#status-{id}" if id else status_href(status)


def link_field(value: str) -> str:
    return (f'<a rel="me" href="{escape(value)}">{escape(value)}</a>'
            if value.startswith("https://") or value.startswith("http://") else
            sanitize_html(value))


def excerpt(html: Optional[str], length: int = 120) -> str:
    text = " ".join((strip_tags(BREAKS.sub(" ", html or "")) or "").split())

    if len(text) <= length:
        return text

    cut = text.rfind(" ", 0, length + 1)

    return text[:cut if cut > 0 else length].rstrip() + "\u2026"


def breakdown_title(status) -> str:
    reactions = (status.get("pleroma") if isinstance(status, dict) else getattr(status, "pleroma", None)) or {}
    return ", ".join(f"{entry['name']} {entry['count']}"
                     for entry in reactions.get("emoji_reactions", [])) or "React"


def build_environment(standard_dir, theme_dir):
    environment = Environment(loader=build_loader(standard_dir, theme_dir),
                              autoescape=select_autoescape(["html", "xml"]))
    environment.filters.update(sanitize=sanitize_html,
                               link_field=link_field,
                               excerpt=excerpt,
                               profile_href=profile_href,
                               status_href=status_href,
                               focus_href=focus_href,
                               rfc822=rfc822,
                               relative_time=relative_time,
                               local_minutes=local_minutes)
    environment.globals.update(media_rows=media_rows,
                               breakdown_title=breakdown_title,
                               emoji_tones=emoji.tones,
                               emoji_toned=emoji.toned,
                               supported_languages=lambda: sorted(supported()))
    return environment


def environment():
    global _instance

    if _instance is None:
        _instance = build_environment(STANDARD_TEMPLATES, config().get("client", {}).get("theme_dir"))

    return _instance


def _reset_environment():
    global _instance
    _instance = None

