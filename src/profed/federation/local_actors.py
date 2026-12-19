# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio
from typing import Callable

from profed.topics import organization_actors, person


def on_local_actors(build: Callable[[dict], tuple]) -> tuple:
    person_events, person_rebuild, person_reset = build(person)
    organization_events, organization_rebuild, organization_reset = build(organization_actors)

    async def handle_events() -> None:
        await asyncio.gather(person_events(), organization_events())

    async def rebuild() -> None:
        await person_rebuild()
        await organization_rebuild()

    def reset_last_seen(sequence_id: int) -> None:
        person_reset(sequence_id)
        organization_reset(sequence_id)

    return handle_events, rebuild, reset_last_seen

