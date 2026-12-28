# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from profed.federation.claims import make_claims
from profed.topics import link_preview_resolution
from .storage import storage


handle_events, rebuild = make_claims(link_preview_resolution, storage)

