# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import re
from datetime import datetime, timezone
from email.utils import format_datetime
from functools import cache
from pathlib import Path
from typing import Optional

from jinja2 import ChoiceLoader, Environment, FileSystemLoader, select_autoescape

from profed import emoji
from profed.contacts import Contact, classified
from profed.components.client.media import media_rows
from profed.core.config import config
from profed.identity import domain, is_local
from profed.languages import supported
from profed.logos import logo_of
from profed.models.mastodon import placeholder_avatar, placeholder_header
from profed.sanitize import sanitize_html, strip_tags


def standard_templates() -> Path:
    return Path(__file__).parent / "templates"


@cache
def breaks() -> re.Pattern:
    return re.compile(r"<br\s*/?>|</p\s*>", re.IGNORECASE)


def relative_steps() -> tuple[tuple[int, str, str, int], ...]:
    return ((60, "a minute", "minutes", 1),
            (24, "an hour", "hours", 60),
            (7, "a day", "days", 1440),
            (4, "a week", "weeks", 10080),
            (12, "a month", "months", 43200))


def build_loader(standard_dir, theme_dir):
    return ChoiceLoader([FileSystemLoader(str(directory))
                         for directory in ([theme_dir, standard_dir]
                                           if theme_dir else
                                           [standard_dir])])


def rfc822(timestamp: str) -> str:
    try:
        return format_datetime(datetime.fromisoformat(timestamp))
    except (TypeError, ValueError):
        return ""


def parsed_time(timestamp) -> Optional[datetime]:
    def zoned(parsed: datetime) -> datetime:
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)

    try:
        return zoned(datetime.fromisoformat(timestamp.replace("Z", "+00:00")))
    except (AttributeError, TypeError, ValueError):
        return None


def ago(count: int, singular: str, plural: str) -> str:
    return f"{singular} ago" if count == 1 else f"{count} {plural} ago"


def relative_time(timestamp: str, now=None) -> str:
    def phrased(minutes: int) -> str:
        return ("just now" if minutes < 1 else
                next((ago(minutes // factor, singular, plural)
                      for limit, singular, plural, factor in relative_steps()
                      if minutes // factor < limit),
                     ago(minutes // 525600, "a year", "years")))

    def since(parsed: datetime) -> int:
        return int(((now or datetime.now(timezone.utc)) - parsed).total_seconds() // 60)

    parsed = parsed_time(timestamp)
    return phrased(since(parsed)) if parsed is not None else ""


def local_minutes(timestamp: str) -> str:
    parsed = parsed_time(timestamp)
    return parsed.strftime("%Y-%m-%d %H:%M") if parsed else ""


def qualified(acct: str) -> str:
    return acct if "@" in acct else f"{acct}@{domain()}"


def is_remote(acct: str) -> bool:
    return not is_local(qualified(acct))


def profile_href(account) -> str:
    acct = (account or {}).get("acct")
    return f"https://{domain()}/@{acct}" if acct else (account or {}).get("url", "")


def status_href(status) -> str:
    status_id = (status or {}).get("id")
    return f"https://{domain()}/statuses/{status_id}" if status_id else (status or {}).get("url", "")


def focus_href(status) -> str:
    status_id = (status or {}).get("id")
    return f"{status_href(status)}#status-{status_id}" if status_id else status_href(status)


def credited(status) -> list[dict]:
    return ((status or {}).get("profed") or {}).get("attributed_to") or []


def contact(value: str, name: str) -> Contact:
    return classified(name, value)


def logo(found: Contact, name: str, software: Optional[str]) -> Optional[str]:
    return logo_of(found, name, software)


def plain(html: Optional[str]) -> str:
    return " ".join((strip_tags(breaks().sub(" ", html or "")) or "").split())


def excerpt(html: Optional[str], length: int = 120) -> str:
    def shortened(text: str) -> str:
        cut = text.rfind(" ", 0, length + 1)
        return text[:cut if cut > 0 else length].rstrip() + "\u2026"

    def fitted(text: str) -> str:
        return text if len(text) <= length else shortened(text)

    return fitted(plain(html))


def breakdown_title(status) -> str:
    reactions = (status.get("pleroma") if isinstance(status, dict) else getattr(status, "pleroma", None)) or {}
    return ", ".join(f"{entry['name']} {entry['count']}"
                     for entry in reactions.get("emoji_reactions", [])) or "React"


def is_picture(url: Optional[str]) -> bool:
    return bool(url) and url not in (placeholder_avatar(), placeholder_header())


def build_environment(standard_dir, theme_dir):
    built = Environment(loader=build_loader(standard_dir, theme_dir), autoescape=select_autoescape(["html", "xml"]))
    built.filters.update(sanitize=sanitize_html,
                         contact=contact,
                         logo=logo,
                         excerpt=excerpt,
                         qualified=qualified,
                         profile_href=profile_href,
                         status_href=status_href,
                         focus_href=focus_href,
                         credited=credited,
                         rfc822=rfc822,
                         relative_time=relative_time,
                         local_minutes=local_minutes)
    built.tests.update(picture=is_picture, remote=is_remote)
    built.globals.update(media_rows=media_rows,
                         breakdown_title=breakdown_title,
                         emoji_tones=emoji.tones,
                         emoji_toned=emoji.toned,
                         supported_languages=lambda: sorted(supported()))
    return built


@cache
def environment() -> Environment:
    return build_environment(standard_templates(), config().get("client", {}).get("theme_dir"))


def reset_environment() -> None:
    environment.cache_clear()

