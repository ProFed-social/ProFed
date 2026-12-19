# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from profed.federation.actor_accounts import CountingStorage, actor_accounts
from profed.handles import is_marked_as_organization
from profed.topics import organization_actors

from . import storage


async def stored() -> CountingStorage:
    return await storage.storage()


handle_organization_events, handle_followers_events, handle_statuses_events = \
    actor_accounts(organization_actors, stored, is_marked_as_organization)

