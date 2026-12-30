# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import timedelta

from profed.core.config import capture_config
from profed.core.config.database import with_database_defaults


cfg: dict = {}


@capture_config(cfg)
def parse(raw: dict, database: dict) -> dict:
    return with_database_defaults(raw | {"min_wait": timedelta(seconds=int(raw.get("min_wait", 86400))),
                                         "max_wait": timedelta(seconds=int(raw.get("max_wait", 1209600))),
                                         "ramp": timedelta(days=int(raw.get("ramp_days", 90))),
                                         "lookback": timedelta(days=int(raw.get("lookback_days", 30))),
                                         "lease": float(raw.get("lease", 900)),
                                         "max_pages": int(raw.get("max_pages", 100)),
                                         "max_bytes": int(raw.get("max_bytes", 8 * 1024 * 1024)),
                                         "sweep_interval": float(raw.get("sweep_interval", 3600))},
                                  database)

