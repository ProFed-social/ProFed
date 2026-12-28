# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from profed.federation.claims import make_claims
from profed.topics import me_link_resolution
from .storage import storage


handle_events, rebuild = make_claims(me_link_resolution, storage)

