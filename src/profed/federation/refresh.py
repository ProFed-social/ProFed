# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime, timedelta
from typing import Optional
from profed.http.dates import parse_http_date


def modified_at(row: dict, now: datetime) -> datetime:
    stated = parse_http_date((row or {}).get("last_modified"))
    return (stated
            if stated is not None and stated <= now else
            (row or {}).get("stable_since") or now)


def refresh_interval(age: timedelta, config: dict) -> timedelta:
    minimum, maximum, ramp = config["min_wait"], config["max_wait"], config["ramp"]
    return min(maximum, minimum + (maximum - minimum) * (age / ramp))


def stable_since(seen, known: Optional[dict], now: datetime) -> datetime:
    def kept(value, previous) -> bool:
        return value is not None and value == previous

    return (known["stable_since"]
            if known is not None and (seen.state != "read" or
                                      kept(seen.etag, known.get("etag")) or
                                      kept(seen.content_hash, known.get("content_hash"))) else
            now)


def carried(seen, known: Optional[dict], now: datetime) -> dict:
    return {"checked_at": now.isoformat(),
            "stable_since": stable_since(seen, known, now).isoformat(),
            "last_modified": seen.last_modified or (known or {}).get("last_modified"),
            "etag": seen.etag or (known or {}).get("etag"),
            "content_hash": seen.content_hash or (known or {}).get("content_hash")}


def next_look_at(seen, known: Optional[dict], now: datetime, config: dict) -> datetime:
    return now + refresh_interval(now - modified_at({"stable_since": stable_since(seen, known, now),
                                                     "last_modified": (seen.last_modified or
                                                                       (known or {}).get("last_modified"))},
                                                    now),
                                  config)

