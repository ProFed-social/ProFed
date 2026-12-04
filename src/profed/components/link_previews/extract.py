# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from profed.links import attachments


def link_urls(obj) -> list:
    return list(dict.fromkeys(entry["href"]
                              for entry in attachments(obj)
                              if isinstance(entry, dict) and
                                 entry.get("type") == "Link" and
                                 isinstance(entry.get("href"), str)))


def object_url(activity) -> str | None:
    def get_id(obj):
        return obj.get("id") if isinstance(obj, dict) else obj if isinstance(obj, str) else None

    return get_id(activity.get("object") if isinstance(activity, dict) else None)

