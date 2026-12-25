# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime, timedelta
from typing import Optional
from profed.http.dates import parse_http_date


INITIAL_RETRY = 300
RETRY_MULTIPLIER = 2
MAX_RETRY = 86400
MAX_TOTAL = 172800
LEASE = 120.0


def backoff(attempt: int, config: dict) -> float:
    return min(int(config.get("initial_retry", INITIAL_RETRY))
               * float(config.get("retry_multiplier", RETRY_MULTIPLIER)) ** (attempt - 1),
               int(config.get("max_retry", MAX_RETRY)))


def asked_for(value, now: datetime) -> Optional[datetime]:
    def seconds(value):
        return now + timedelta(seconds=int(value)) if str(value).strip().lstrip("+").isdigit() else None

    return None if not value else (seconds(value) or parse_http_date(value))


def retry_after(value, now: datetime, config: dict) -> Optional[datetime]:
    def capped(asked):
        return min(max(asked, now), now + timedelta(seconds=int(config.get("max_retry", MAX_RETRY))))

    def of(asked):
        return None if asked is None else capped(asked)

    return of(asked_for(value, now))


def due_at(failed_at: datetime, attempt: int, config: dict, asked=None) -> datetime:
    return max(failed_at + timedelta(seconds=backoff(attempt, config)),
               retry_after(asked, failed_at, config) or failed_at)


def exhausted(first_attempt_at: Optional[datetime], now: datetime, config: dict) -> bool:
    return (first_attempt_at is not None and
            (now - first_attempt_at).total_seconds() > int(config.get("max_total", MAX_TOTAL)))


def leased(attempt_at: Optional[datetime], now: datetime, config: dict) -> bool:
    return attempt_at is not None and now < attempt_at + timedelta(seconds=float(config.get("lease", LEASE)))

