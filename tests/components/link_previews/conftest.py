# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest
from datetime import timedelta
from unittest.mock import patch
from profed.components.link_previews import storage as storage_module
from profed.components.link_previews.config import cfg, known_embed_hosts, known_endpoints
from _fakes import FakeClaimStorage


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


class FakeStorage(FakeClaimStorage):
    def __init__(self):
        super().__init__()
        self.links = {}
        self.previews = {}

    def subjects(self):
        return {link_url: {"object_url": object_url, "link_url": link_url}
                for object_url, links in self.links.items()
                for link_url in links}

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

    async def orphaned(self):
        return [{"link_url": link_url}
                for link_url in sorted(self.previews)
                if not any(link_url in links for links in self.links.values())]


@pytest.fixture
def component():
    with patch.dict(cfg, settings(), clear=True):
        backup = storage_module._instance
        storage_module._instance = FakeStorage()

        yield storage_module._instance

        storage_module._instance = backup

