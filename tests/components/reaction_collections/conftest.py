# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest
from datetime import timedelta
from unittest.mock import patch
from profed.components.reaction_collections import storage as storage_module
from profed.components.reaction_collections.config import cfg
from _fakes import FakeClaimStorage


class FakeStorage(FakeClaimStorage):
    def __init__(self):
        super().__init__()
        self.known = {}
        self.readings = {}

    def subjects(self):
        return {object_url: {"object_url": object_url, "collection_url": collection_url}
                for object_url, collection_url in self.known.items()}

    async def remember(self, object_url, collection_url):
        self.known[object_url] = collection_url

    async def forget(self, object_url):
        self.known.pop(object_url, None)

    async def record_reading(self, object_url, stable_since, content_hash):
        self.readings[object_url] = {"object_url": object_url,
                                     "stable_since": stable_since,
                                     "content_hash": (content_hash or
                                                      self.readings.get(object_url, {}).get("content_hash"))}

    async def reading_of(self, object_url):
        return self.readings.get(object_url)


@pytest.fixture
def store():
    with patch.dict(cfg,
                    {"max_pages": 500,
                     "min_wait": timedelta(hours=1),
                     "max_wait": timedelta(days=30),
                     "ramp": timedelta(days=90),
                     "lease": 300.0,
                     "sweep_interval": 3600.0},
                    clear=True):
        backup = storage_module._instance
        storage_module._instance = FakeStorage()

        yield storage_module._instance

        storage_module._instance = backup

