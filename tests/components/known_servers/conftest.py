# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest
from datetime import timedelta
from unittest.mock import patch
from profed.components.known_servers import storage as storage_module
from profed.components.known_servers.config import cfg
from _fakes import FakeClaimStorage


class FakeStorage(FakeClaimStorage):
    def __init__(self):
        super().__init__()
        self.hosts = set()
        self.checks = {}

    def subjects(self):
        return {host: {"host": host} for host in self.hosts}

    async def remember_host(self, host):
        self.hosts.add(host)

    async def forget_host(self, host):
        self.hosts.discard(host)

    async def record_check(self, host, checked_at, stable_since, last_modified, etag, content_hash):
        self.checks[host] = {"host": host,
                             "checked_at": checked_at,
                             "stable_since": stable_since,
                             "last_modified": last_modified,
                             "etag": etag,
                             "content_hash": content_hash}

    async def check_of(self, host):
        return self.checks.get(host)


@pytest.fixture
def component():
    with patch.dict(cfg,
                    {"min_wait": timedelta(days=1),
                     "max_wait": timedelta(days=30),
                     "ramp": timedelta(days=90),
                     "lease": 300.0,
                     "sweep_interval": 3600.0},
                    clear=True):
        backup = storage_module._instance
        storage_module._instance = FakeStorage()

        yield storage_module._instance

        storage_module._instance = backup

