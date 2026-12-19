# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from profed.federation.actor_activities import actor_activities
from profed.topics import person


handle_person_events, rebuild, reset_last_seen = actor_activities(person)

