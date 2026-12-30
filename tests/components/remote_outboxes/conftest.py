# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import timedelta
from unittest.mock import patch

import pytest

from profed.components.remote_outboxes import storage as storage_module
from profed.components.remote_outboxes.config import cfg
from _fakes import FakeClaimStorage


class FakeStorage(FakeClaimStorage):
    def __init__(self):
        super().__init__()
        self.actors = {}
        self.follows = {}
        self.outboxes = {}
        self.arrivals = []
        self.received = set()
        self.looks = {}
        self.profiles = {}
        self.kept_from = []

    def subjects(self):
        return self.actors

    def deadline_of(self, object_id):
        return (super().deadline_of(object_id)
                if self.claims.get(object_id, {}).get("state") in ("attempting", "failed", "tombstone") else
                self.actors[object_id]["due_at"])

    async def follow(self, username, actor_url, followed_at):
        self.follows.setdefault((username, actor_url), followed_at)

    async def unfollow(self, username, actor_url):
        self.follows.pop((username, actor_url), None)

    async def remember_outbox(self, actor_url, outbox_url):
        self.outboxes[actor_url] = outbox_url

    async def record_arrival(self, *arrival):
        self.arrivals.append(arrival)

    async def forget_received(self, kept_from):
        self.kept_from.append(kept_from)

    async def record_look(self, actor_url, looked_at, next_due_at):
        self.looks[actor_url] = (looked_at, next_due_at)

    async def remember_profile(self, username, document):
        self.profiles[username] = document

    async def forget_profile(self, username):
        self.profiles.pop(username, None)

    async def followers_of(self, actor_url):
        return [{"username": username, "followed_at": followed_at}
                for (username, followed), followed_at in sorted(self.follows.items())
                if followed == actor_url]

    async def received_by(self, usernames, object_keys):
        return {(username, key) for username, key in self.received if username in usernames and key in object_keys}

    async def profile_of_one(self, usernames):
        return next(({"username": username, "document": self.profiles[username]}
                     for username in sorted(usernames)
                     if username in self.profiles),
                    None)


@pytest.fixture
def store():
    with patch.dict(cfg,
                    {"min_wait": timedelta(days=1),
                     "max_wait": timedelta(days=14),
                     "ramp": timedelta(days=90),
                     "lookback": timedelta(days=30),
                     "lease": 900.0,
                     "max_pages": 100,
                     "max_bytes": 4096,
                     "sweep_interval": 3600.0},
                    clear=True):
        backup = storage_module._instance
        storage_module._instance = FakeStorage()

        yield storage_module._instance

        storage_module._instance = backup

