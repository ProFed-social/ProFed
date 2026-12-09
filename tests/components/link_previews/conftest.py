# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest
from datetime import timedelta
from unittest.mock import patch
from profed.components.link_previews import storage as storage_module
from profed.components.link_previews import worker
from profed.components.link_previews.config import cfg, known_embed_hosts, known_endpoints


def settings() -> dict:
    return {"min_wait": timedelta(hours=1),
            "max_wait": timedelta(days=30),
            "ramp": timedelta(days=180),
            "absent_wait": timedelta(days=1),
            "lease": 300.0,
            "max_bytes": 8388608,
            "sweep_interval": 3600.0,
            "oembed_endpoints": known_endpoints(),
            "embed_hosts": known_embed_hosts()}


class FakeStorage:
    def __init__(self):
        self.links = {}
        self.previews = {}
        self.claims = {}

    async def replace_links(self, object_url, link_urls):
        self.links[object_url] = list(link_urls)

    async def forget_object(self, object_url):
        self.links.pop(object_url, None)

    async def links_of(self, object_url):
        return sorted(self.links.get(object_url, []))

    async def record_preview(self, link_url, state, card, checked_at, stable_since, last_modified, etag, chash):
        self.previews[link_url] = {"link_url": link_url,
                                   "state": state,
                                   "card": card,
                                   "checked_at": checked_at,
                                   "stable_since": stable_since,
                                   "last_modified": last_modified,
                                   "etag": etag,
                                   "content_hash": chash}

    async def forget_preview(self, link_url):
        self.previews.pop(link_url, None)

    async def preview_of(self, link_url):
        return self.previews.get(link_url)

    async def record_resolution(self, link_url, cycle, attempt, state, logged_at, next_due_at):
        def of_the_cycle():
            return (self.claims.get(link_url) or {}) if (self.claims.get(link_url) or {}).get("cycle") == cycle else {}

        def times(before, started, settled):
            return {"first_attempt_at": before.get("first_attempt_at") or started,
                    "attempted_at": started or before.get("attempted_at"),
                    "settled_at": settled or before.get("settled_at"),
                    "next_due_at": next_due_at or before.get("next_due_at")}

        self.claims[link_url] = {"link_url": link_url,
                                 "cycle": cycle,
                                 "attempt": attempt,
                                 "state": state,
                                 **times(of_the_cycle(),
                                         logged_at if state == "attempting" else None,
                                         None if state == "attempting" else logged_at)}

    async def claim_of(self, link_url):
        return self.claims.get(link_url)

    async def orphaned(self):
        return [{"link_url": link_url}
                for link_url in sorted(self.previews)
                if not any(link_url in links for links in self.links.values())]

    async def due(self, now, lease):
        def waiting(claim):
            return (claim["attempted_at"] > now - lease
                    if claim["state"] == "attempting" else
                    (claim["next_due_at"] or now) > now)

        return [{"link_url": link_url}
                for link_url in sorted({link for links in self.links.values() for link in links})
                if self.claims.get(link_url) is None or not waiting(self.claims[link_url])]


class FakeWorkers:
    def __init__(self):
        self.submitted = []

    def submit(self, key, item=None):
        self.submitted.append(key)

    def start(self, keys=()):
        return None


@pytest.fixture
def component():
    def swapped(store, workers):
        storage_module._instance = store
        worker._workers = workers

    with patch.dict(cfg, settings(), clear=True):
        backup = (storage_module._instance, worker._workers)
        swapped(FakeStorage(), FakeWorkers())

        yield storage_module._instance

        swapped(*backup)

