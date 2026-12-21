# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import re
from typing import Optional

from profed.contacts import Contact, host_of


def hosts() -> dict[str, str]:
    return {"github.com": "github",
            "gitlab.com": "gitlab",
            "codeberg.org": "codeberg",
            "sr.ht": "sourcehut",
            "linkedin.com": "linkedin",
            "xing.com": "xing",
            "bsky.app": "bluesky",
            "facebook.com": "facebook",
            "fb.com": "facebook",
            "x.com": "x",
            "twitter.com": "x",
            "instagram.com": "instagram",
            "threads.net": "threads",
            "threads.com": "threads",
            "youtube.com": "youtube",
            "youtu.be": "youtube",
            "t.me": "telegram",
            "telegram.me": "telegram",
            "slack.com": "slack",
            "matrix.to": "matrix",
            "signal.me": "signal",
            "signal.group": "signal",
            "wa.me": "whatsapp",
            "whatsapp.com": "whatsapp",
            "orcid.org": "orcid",
            "researchgate.net": "researchgate",
            "scholar.google.com": "googlescholar",
            "stackoverflow.com": "stackoverflow",
            "liberapay.com": "liberapay",
            "buymeacoffee.com": "buymeacoffee",
            "patreon.com": "patreon",
            "ko-fi.com": "kofi",
            "opencollective.com": "opencollective",
            "bandcamp.com": "bandcamp",
            "spotify.com": "spotify",
            "soundcloud.com": "soundcloud",
            "paypal.me": "paypal",
            "paypal.com": "paypal",
            "keyoxide.org": "keyoxide",
            "bandwagon.fm": "emissary"}


def software() -> dict[str, str]:
    return {**{name: name
               for name in ("mastodon", "misskey", "pleroma", "akkoma", "friendica", "lemmy", "mbin", "peertube",
                            "pixelfed", "firefish", "hubzilla", "diaspora", "forgejo", "gitea", "gitlab", "mattermost",
                            "gotosocial", "funkwhale", "emissary", "iceshrimp", "profed")},
            "iceshrimp.net": "iceshrimp"}


def named() -> tuple[tuple[str, str], ...]:
    return (tuple((key, key) for key in dict.fromkeys(software().values())) +
            (("delta[ -]?chat", "deltachat"), ("keyoxide", "keyoxide"), ("bandwagon", "emissary")))


def services() -> dict[str, str]:
    return {"xmpp": "xmpp",
            "matrix": "matrix",
            "signal": "signal",
            "whatsapp": "whatsapp",
            "imessage": "imessage",
            "deltachat": "deltachat",
            "teams": "chat",
            "sip": "phone",
            "paypal": "paypal"}


def brands() -> dict[str, str]:
    return {"diaspora": "diaspora",
            "nostr": "nostr",
            "lightning": "lightning",
            "bitcoin": "bitcoin",
            "paypal": "paypal"}


def symbols() -> dict[str, str]:
    return {"url": "link", "email": "mail", "tel": "phone", "fax": "fax", "impp": "chat", "fediverse": "fediverse"}


def keys() -> tuple[str, ...]:
    return tuple(sorted({*hosts().values(),
                         *software().values(),
                         *(key for pattern, key in named()),
                         *services().values(),
                         *brands().values(),
                         *symbols().values()}))


def hosted(host: Optional[str]) -> Optional[str]:
    def matches(domain: str) -> bool:
        return host == domain or (host or "").endswith(f".{domain}")

    return next((key for domain, key in hosts().items() if matches(domain)), None)


def decided(contact: Contact) -> Optional[str]:
    return (services().get(contact.service or "") or
            brands().get(contact.kind) or
            (hosted(host_of(contact)) if contact.kind == "url" else None))


def by_name(name: str) -> Optional[str]:
    return next((key for pattern, key in named() if re.search(rf"\b(?:{pattern})\b", name, re.IGNORECASE)), None)


def logo_of(contact: Contact, name: str, software_name: Optional[str]) -> Optional[str]:
    return (decided(contact) or
            (software().get((software_name or "").lower()) or by_name(name)
             if contact.kind in ("url", "fediverse") else
             None) or
            symbols().get(contact.kind))


def wanted_host(contact: Contact) -> Optional[str]:
    return host_of(contact) if decided(contact) is None else None

