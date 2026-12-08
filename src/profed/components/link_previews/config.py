# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import timedelta
from profed.core.config import capture_config
from profed.core.config.database import with_database_defaults


cfg: dict = {}


def known_endpoints() -> dict:
    return {"youtube.com": "https://www.youtube.com/oembed",
            "youtu.be": "https://www.youtube.com/oembed",
            "vimeo.com": "https://vimeo.com/api/oembed.json",
            "soundcloud.com": "https://soundcloud.com/oembed",
            "dailymotion.com": "https://www.dailymotion.com/services/oembed"}


def known_embed_hosts() -> dict:
    return {"www.youtube.com": "www.youtube-nocookie.com", "youtube.com": "www.youtube-nocookie.com"}


@capture_config(cfg)
def parse(raw: dict, database: dict) -> dict:
    return with_database_defaults(raw | {"min_wait": timedelta(seconds=int(raw.get("min_wait", 3600))),
                                         "max_wait": timedelta(seconds=int(raw.get("max_wait", 2592000))),
                                         "ramp": timedelta(days=int(raw.get("ramp_days", 180))),
                                         "absent_wait": timedelta(seconds=int(raw.get("absent_wait", 86400))),
                                         "claim_timeout": timedelta(seconds=int(raw.get("claim_timeout", 300))),
                                         "max_bytes": int(raw.get("max_bytes", 8388608)),
                                         "give_up_after": int(raw.get("give_up_after", 10)),
                                         "sweep_interval": float(raw.get("sweep_interval", 3600)),
                                         "oembed_endpoints": {**known_endpoints(), **raw.get("oembed_endpoints", {})},
                                         "embed_hosts": {**known_embed_hosts(), **raw.get("embed_hosts", {})}},
                                  database)

