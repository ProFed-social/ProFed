# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime, timezone
from typing import Optional


def moment_of(value) -> Optional[datetime]:
    def aware(moment: datetime) -> datetime:
        return moment if moment.tzinfo is not None else moment.replace(tzinfo=timezone.utc)

    try:
        return aware(datetime.fromisoformat(value))
    except (TypeError, ValueError):
        return None

