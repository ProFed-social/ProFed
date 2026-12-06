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
            "claim_timeout": timedelta(minutes=5),
            "give_up_after": 3,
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

    async def record_preview(self,
                             link_url,
                             state,
                             cycle,
                             card,
                             checked_at,
                             stable_since,
                             next_due_at,
                             last_modified,
                             etag,
                             content_hash):
        self.previews[link_url] = {"link_url": link_url,
                                   "state": state,
                                   "cycle": cycle,
                                   "card": card,
                                   "checked_at": checked_at,
                                   "stable_since": stable_since,
                                   "next_due_at": next_due_at,
                                   "failures": 0,
                                   "last_modified": last_modified,
                                   "etag": etag,
                                   "content_hash": content_hash}

    async def record_failure(self, link_url, state, cycle, checked_at, next_due_at, failures):
        self.previews[link_url] = {**self.previews.get(link_url, {"link_url": link_url,
                                                                  "state": state,
                                                                  "card": None,
                                                                  "stable_since": checked_at,
                                                                  "last_modified": None,
                                                                  "etag": None,
                                                                  "content_hash": None}),
                                   "cycle": cycle,
                                   "checked_at": checked_at,
                                   "next_due_at": next_due_at,
                                   "failures": failures}

    async def forget_preview(self, link_url):
        self.previews.pop(link_url, None)

    async def preview_of(self, link_url):
        return self.previews.get(link_url)

    async def record_claim(self, link_url, cycle, attempt, claimed_at):
        self.claims[link_url] = {"link_url": link_url,
                                 "cycle": cycle,
                                 "attempt": attempt,
                                 "claimed_at": claimed_at}

    async def claim_of(self, link_url):
        return self.claims.get(link_url)

    async def unchecked(self):
        return [{"link_url": link_url}
                for link_url in sorted({link for links in self.links.values() for link in links})
                if link_url not in self.previews]

    async def due(self, now):
        return [{"link_url": row["link_url"],
                 "cycle": row["cycle"],
                 "still_linked": any(row["link_url"] in links for links in self.links.values())}
                for row in self.previews.values()
                if row["next_due_at"] <= now]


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

