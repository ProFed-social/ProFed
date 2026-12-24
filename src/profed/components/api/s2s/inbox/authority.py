# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from typing import Optional

from profed.models.activity_pub.attribution import origin
from profed.models.activity_pub.audience import id_of


def verbs_for_own_objects() -> set[str]:
    return {"Create", "Update", "Delete", "Undo"}


def speaks_for_itself(signer: str, event_type: str, activity_id: str, activity: dict) -> bool:
    def own(url: Optional[str]) -> bool:
        return url is None or origin(url) == origin(signer)

    return (id_of(activity.get("actor")) == signer and
            own(activity_id) and
            (event_type not in verbs_for_own_objects() or own(id_of(activity.get("object")))))

