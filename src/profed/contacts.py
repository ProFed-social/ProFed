# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import re
from typing import Callable, NamedTuple, Optional
from urllib.parse import quote, urlsplit

from profed.sanitize import strip_tags


def properties() -> dict[str, str]:
    return {"url": "u-url",
            "email": "u-email",
            "tel": "p-tel",
            "impp": "u-impp",
            "fediverse": "u-x-fediverse",
            "diaspora": "p-x-diaspora",
            "nostr": "p-x-nostr",
            "lightning": "u-x-lightning",
            "bitcoin": "p-x-bitcoin",
            "paypal": "p-x-paypal"}


class Contact(NamedTuple):
    kind: str
    text: str
    href: Optional[str] = None
    value: Optional[str] = None
    service: Optional[str] = None
    fallback: Optional[str] = None

    @property
    def mf2(self) -> Optional[str]:
        return properties().get(self.kind)


def plain(value: str) -> str:
    return " ".join((strip_tags(value) or "").split())


def addressed(text: str) -> str:
    return text.split("?", 1)[0]


def matrix_user(user: str) -> Contact:
    return Contact("impp",
                   f"@{user}",
                   href=f"matrix:u/{user}",
                   service="matrix",
                   fallback=f"https://matrix.to/#/@{user}")


def matrix(uri: str, rest: str) -> Contact:
    def room(alias: str) -> Contact:
        return Contact("impp", f"#{alias}", href=uri, service="matrix", fallback=f"https://matrix.to/#/#{alias}")

    return (matrix_user(addressed(rest)[2:]) if rest.startswith("u/") else
            room(addressed(rest)[2:]) if rest.startswith("r/") else
            Contact("impp", uri, href=uri, service="matrix"))


def web(uri: str) -> Optional[Contact]:
    return None if any(character.isspace() for character in uri) else Contact("url", uri, href=uri)


def schemes() -> dict[str, Callable[[str, str], Optional[Contact]]]:
    return {"https": lambda uri, rest: web(uri),
            "http": lambda uri, rest: web(uri),
            "mailto": lambda uri, rest: Contact("email", addressed(rest), href=uri),
            "tel": lambda uri, rest: Contact("tel", rest, href=uri),
            "xmpp": lambda uri, rest: Contact("impp", addressed(rest), href=uri, service="xmpp"),
            "sip": lambda uri, rest: Contact("impp", addressed(rest), href=uri, service="sip"),
            "sips": lambda uri, rest: Contact("impp", addressed(rest), href=uri, service="sip"),
            "imessage": lambda uri, rest: Contact("impp", addressed(rest), href=uri, service="imessage"),
            "matrix": matrix,
            "lightning": lambda uri, rest: Contact("lightning", addressed(rest), href=uri),
            "bitcoin": lambda uri, rest: Contact("bitcoin", addressed(rest), href=uri)}


def by_scheme(text: str) -> Optional[Contact]:
    def read(found: Optional[re.Match]) -> Optional[Contact]:
        return (schemes()[found[1].lower()](f"{found[1].lower()}:{found[2]}", found[2])
                if found is not None and found[1].lower() in schemes() else
                None)

    return read(re.fullmatch(r"([A-Za-z][A-Za-z0-9+.-]*):(\S.*)", text))


def named(name: str, pattern: str) -> bool:
    return re.search(rf"\b(?:{pattern})\b", name, re.IGNORECASE) is not None


def is_phone(text: str) -> bool:
    return (re.fullmatch(r"\+?\(?[0-9][0-9 ()./-]*[0-9]", text) is not None and
            sum(character.isdigit() for character in text) >= 7 and
            re.fullmatch(r"[0-9]{1,4}[./-][0-9]{1,2}[./-][0-9]{1,4}", text) is None)


def dialled(text: str) -> str:
    return (f"+{re.sub(r'[^0-9]', '', text.replace('(0)', ''))}"
            if text.startswith("+") else
            re.sub(r"[^0-9]", "", text))


def phone(name: str, text: str) -> Contact:
    def international(number: str) -> Contact:
        return (Contact("tel", text, href=f"https://signal.me/#p/{number}", service="signal")
                if named(name, "signal") else
                Contact("tel", text, href=f"https://wa.me/{number[1:]}", service="whatsapp")
                if named(name, "whatsapp") else
                Contact("tel", text, href=f"tel:{number}"))

    return (Contact("fax", text) if named(name, "fax") else
            international(dialled(text)) if text.startswith("+") else
            Contact("tel", text, href=f"tel:{dialled(text)}"))


def fediverse(text: str, user: str, host: str, service: Optional[str] = None) -> Contact:
    return Contact("fediverse", text, href=f"/@{user}@{host}", value=f"acct:{user}@{host}", service=service)


def by_shape(name: str, text: str) -> Optional[Contact]:
    def handle(found: Optional[re.Match]) -> Optional[Contact]:
        return (None if found is None else
                fediverse(text, found[2], found[3]) if found[1] == "@" else
                fediverse(text, found[2], found[3], "group") if found[1] == "!" else
                Contact("bitcoin", text))

    def chat(found: Optional[re.Match]) -> Optional[Contact]:
        return matrix_user(found[1]) if found is not None else None

    return (handle(re.fullmatch(r"([@!₿])([^@\s]+)@([^@\s]+\.[^@\s]+)", text)) or
            chat(re.fullmatch(r"@([^:@\s]+:[^:@\s]+)", text)) or
            (phone(name, text) if is_phone(text) else None))


def services() -> tuple[tuple[str, Callable[[str], Contact]], ...]:
    return (("paypal", lambda address: Contact("paypal", address)),
            ("xmpp|jabber|snikket|conversations|quicksy|monal|gajim|dino",
             lambda address: Contact("impp", address, href=f"xmpp:{address}", service="xmpp")),
            ("sip", lambda address: Contact("impp", address, href=f"sip:{address}", service="sip")),
            ("teams",
             lambda address: Contact("impp",
                                     address,
                                     href=f"https://teams.microsoft.com/l/chat/0/0?users={quote(address, safe='')}",
                                     service="teams")),
            ("imessage", lambda address: Contact("impp", address, href=f"imessage:{address}", service="imessage")),
            ("delta[ -]?chat",
             lambda address: Contact("email", address, href=f"mailto:{address}", service="deltachat")),
            ("fediverse|fedi|activitypub|mastodon|misskey|sharkey|firefish|iceshrimp|pleroma|akkoma|friendica|"
             "hubzilla|lemmy|mbin|kbin|peertube|pixelfed|gotosocial|bookwyrm|funkwhale|writefreely|bandwagon|"
             "emissary|profed",
             lambda address: fediverse(address, *address.split("@"))),
            ("diaspora", lambda address: Contact("diaspora", address)),
            ("nostr", lambda address: Contact("nostr", address)),
            ("lightning", lambda address: Contact("lightning", address, href=f"lightning:{address}")),
            ("bitcoin|btc", lambda address: Contact("bitcoin", address)))


def by_name(name: str, text: str) -> Optional[Contact]:
    def addressed_to(address: str) -> Contact:
        return next((shaped(address) for pattern, shaped in services() if named(name, pattern)),
                    Contact("email", address, href=f"mailto:{address}"))

    def paid(found: Optional[re.Match]) -> Optional[Contact]:
        return (Contact("url", text, href=f"https://paypal.me/{found[1]}", service="paypal")
                if found is not None and named(name, "paypal") else
                None)

    return (addressed_to(text) if re.fullmatch(r"[^@\s:/]+@[^@\s/]+\.[^@\s/]+", text) else
            paid(re.fullmatch(r"(?:(?:www\.)?paypal\.me/)?([A-Za-z0-9]+)", text)))


def classified(name: str, value: str) -> Contact:
    def read(text: str) -> Contact:
        return by_scheme(text) or by_shape(name, text) or by_name(name, text) or Contact("text", text)

    return read(plain(value))


def host_of(contact: Contact) -> Optional[str]:
    return (urlsplit(contact.href or "").hostname if contact.kind == "url" else
            (contact.value or "").rsplit("@", 1)[-1].lower() if contact.kind == "fediverse" else
            None)

