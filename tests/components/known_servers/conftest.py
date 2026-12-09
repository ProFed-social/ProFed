# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest
from datetime import timedelta
from profed.components.known_servers import storage as storage_module
from profed.components.known_servers import worker


CONFIG = {"min_wait": timedelta(days=1),
          "max_wait": timedelta(days=30),
          "ramp": timedelta(days=90),
          "lease": 300.0}


class FakeStorage:
    def __init__(self):
        self.hosts = set()
        self.checks = {}
        self.claims = {}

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

    async def record_resolution(self, host, cycle, attempt, state, logged_at, next_due_at):
        def of_the_cycle():
            return (self.claims.get(host) or {}) if (self.claims.get(host) or {}).get("cycle") == cycle else {}

        def times(before, started, settled):
            return {"first_attempt_at": before.get("first_attempt_at") or started,
                    "attempted_at": started or before.get("attempted_at"),
                    "settled_at": settled or before.get("settled_at"),
                    "next_due_at": next_due_at or before.get("next_due_at")}

        self.claims[host] = {"host": host,
                             "cycle": cycle,
                             "attempt": attempt,
                             "state": state,
                             **times(of_the_cycle(),
                                     logged_at if state == "attempting" else None,
                                     None if state == "attempting" else logged_at)}

    async def claim_of(self, host):
        return self.claims.get(host)

    async def due(self, now, lease):
        def waiting(claim):
            return (claim["attempted_at"] > now - lease
                    if claim["state"] == "attempting" else
                    (claim["next_due_at"] or now) > now)

        return [{"host": host}
                for host in sorted(self.hosts)
                if self.claims.get(host) is None or not waiting(self.claims[host])]


class FakeWorkers:
    def __init__(self):
        self.submitted = []

    def submit(self, key, item=None):
        self.submitted.append(key)

    def start(self):
        return None


@pytest.fixture
def component():
    backup_storage = storage_module._instance
    backup_workers = worker._workers
    storage_module._instance = FakeStorage()
    worker._workers = FakeWorkers()
    worker.configure(dict(CONFIG))
    yield storage_module._instance
    storage_module._instance = backup_storage
    worker._workers = backup_workers

