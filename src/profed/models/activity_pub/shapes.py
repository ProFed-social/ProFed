# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime, timezone
from typing import Any, Callable, Optional
from urllib.parse import urlsplit


Shape = dict[str, Callable[[Any], Any]]


def longest_address() -> int:
    return 1000


def listed(value: Any) -> list:
    return value if isinstance(value, list) else [] if value is None else [value]


def most_entries() -> int:
    return 500


def text(value: Any) -> Optional[str]:
    return value if isinstance(value, str) else None


def flag(value: Any) -> Optional[bool]:
    return value if isinstance(value, bool) else None


def whole(value: Any) -> Optional[int]:
    return value if isinstance(value, int) and not isinstance(value, bool) and abs(value) < 2 ** 31 else None


def kind(value: Any) -> Optional[str]:
    return next((name for name in listed(value) if isinstance(name, str) and name), None)


def moment(value: Any) -> Optional[str]:
    try:
        datetime.fromisoformat(value).astimezone(timezone.utc)
        return value
    except (TypeError, ValueError, OverflowError):
        return None


def translations(value: Any) -> Optional[dict]:
    return ({language: entry for language, entry in value.items() if isinstance(entry, str)}
            if isinstance(value, dict) else
            None)


def contexts(value: Any) -> list:
    return [entry for entry in listed(value) if isinstance(entry, (str, dict))]


def splits(candidate: str) -> bool:
    try:
        urlsplit(candidate).port
        return True
    except ValueError:
        return False


def address(value: Any) -> Optional[str]:
    candidate = value.get("id") if isinstance(value, dict) else value

    def usable(found: str) -> bool:
        return 0 < len(found.encode()) <= longest_address() and splits(found)

    return candidate if isinstance(candidate, str) and usable(candidate) else None


def addresses(value: Any) -> list[str]:
    return [found for found in map(address, listed(value)[:most_entries()]) if found is not None]


def link(value: Any) -> Optional[str | dict]:
    return value if address(value.get("href") if isinstance(value, dict) else value) is not None else None


def links(value: Any) -> Any:
    found = [entry for entry in map(link, listed(value)[:most_entries()]) if entry is not None]
    return found if isinstance(value, list) else next(iter(found), None)


def page(value: Any) -> Optional[str]:
    first = next(iter(listed(links(value))), None)
    return first["href"] if isinstance(first, dict) else first


def picture(value: Any) -> Optional[dict]:
    def located(entry: Any) -> Optional[str]:
        return page(entry.get("url") if isinstance(entry, dict) else entry)

    return next(({**(entry if isinstance(entry, dict) else {"type": "Image"}), "url": located(entry)}
                 for entry in listed(value)
                 if located(entry) is not None),
                None)


def shaped(document: dict, shape: Shape) -> dict:
    found = {key: shape[key](value) if key in shape else value for key, value in document.items()}
    return {key: value for key, value in found.items() if value is not None}


def entries(shape: Shape) -> Callable[[Any], list[dict]]:
    return lambda value: [shaped(entry, shape) for entry in listed(value)[:most_entries()] if isinstance(entry, dict)]


def resume_entry(entry: dict) -> dict:
    return {key: [one for one in value if isinstance(one, str)] if isinstance(value, list) else value
            for key, value in entry.items()
            if isinstance(value, (str, list))}


def resume(value: Any) -> Optional[dict]:
    return ({section: [resume_entry(entry) for entry in listed(value.get(section)) if isinstance(entry, dict)]
             for section in ("experience", "education", "skills", "projects", "references")
             if section in value}
            if isinstance(value, dict) else
            None)


def tag_shape() -> Shape:
    return {"type": kind, "id": address, "name": text, "href": address, "icon": picture}


def attachment_shape() -> Shape:
    return {"type": kind,
            "name": text,
            "value": text,
            "mediaType": text,
            "url": links,
            "href": address,
            "filename": text,
            "profed:filename": text,
            "blurhash": text,
            "width": whole,
            "height": whole}


def common_shape() -> Shape:
    return {"@context": contexts,
            "type": kind,
            "id": address,
            "name": text,
            "nameMap": translations,
            "summary": text,
            "summaryMap": translations,
            "published": moment,
            "updated": moment,
            "url": links,
            "tag": entries(tag_shape()),
            "attachment": entries(attachment_shape())}


def object_shape() -> Shape:
    return {**common_shape(),
            "actor": address,
            "object": inner,
            "to": addresses,
            "cc": addresses,
            "attributedTo": lambda value: addresses(value) if isinstance(value, list) else address(value),
            "inReplyTo": reference,
            "content": text,
            "contentMap": translations,
            "sensitive": flag,
            "_misskey_reaction": text}


def inner(value: Any) -> Optional[str | dict]:
    return next((shaped(entry, object_shape()) if isinstance(entry, dict) else entry
                 for entry in listed(value)
                 if isinstance(entry, dict) or address(entry) is not None),
                None)


def reference(value: Any) -> Optional[str | dict]:
    return next((entry for entry in map(inner, listed(value)) if address(entry) is not None), None)


def actor_shape() -> Shape:
    return {**common_shape(),
            "preferredUsername": address,
            "webfinger": address,
            "url": page,
            "icon": picture,
            "image": picture,
            "inbox": address,
            "outbox": address,
            "followers": address,
            "following": address,
            "featured": address,
            "manuallyApprovesFollowers": flag,
            "discoverable": flag,
            "resume": resume}


def webfinger_shape() -> Shape:
    return {"subject": address, "aliases": addresses, "links": entries({"rel": text, "type": text, "href": address})}

