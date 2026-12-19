# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from profed.core.readiness import Ready
from profed.federation.actor_activities import actor_activities
from profed.topics import organization_actors


handle_organization_events, rebuild, reset_last_seen = actor_activities(organization_actors)


async def OrganizationActivities(config: dict, ready: Ready) -> None:
    ready()
    await handle_organization_events()

