# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from profed.federation.server_software import server_software, software_storage


init, storage = software_storage("delivery_distributor")

handle_events, rebuild = server_software(storage)

