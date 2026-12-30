# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime, timezone
from typing import Optional

from profed.identity import status_id_at


def moment_of(value) -> Optional[datetime]:
    def aware(moment: datetime) -> datetime:
        return moment if moment.tzinfo is not None else moment.replace(tzinfo=timezone.utc)

    try:
        return aware(datetime.fromisoformat(value))
    except (TypeError, ValueError):
        return None


def date_of(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def placed(payload: dict, emitted_at: datetime) -> dict:
    def place(published: Optional[datetime], arrived: datetime) -> datetime:
        return (published
                if published is not None and datetime(1970, 1, 1, tzinfo=timezone.utc) < published < arrived else
                arrived)

    def at(moment: datetime) -> dict:
        return {**payload,
                "emitted_at": date_of(moment),
                "status": {**payload["status"],
                           "id": status_id_at(moment, payload["status"]["id"]),
                           "created_at": date_of(moment)}}

    return at(place(moment_of(payload["status"].get("created_at")), moment_of(payload.get("emitted_at")) or emitted_at))

