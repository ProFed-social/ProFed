# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest
from datetime import timedelta
from unittest.mock import patch
from profed.components.me_links import storage as storage_module
from profed.components.me_links.config import cfg
from profed.topics.me_links_topic import link_id
from _fakes import FakeClaimStorage


class FakeStorage(FakeClaimStorage):
    def __init__(self):
        super().__init__()
        self.links = {}
        self.profiles = {}
        self.remembered = {}
        self.verifications = {}

    def subjects(self):
        return {link_id(actor_url, link_url): {"actor_url": actor_url,
                                               "profile_url": self.profiles[actor_url],
                                               "link_url": link_url}
                for actor_url, links in self.links.items()
                for link_url in links}

    async def replace_links(self, actor_url, profile_url, link_urls):
        self.links[actor_url] = list(link_urls)
        self.profiles[actor_url] = profile_url

    async def forget_links(self, actor_url):
        self.links.pop(actor_url, None)
        self.profiles.pop(actor_url, None)

    async def remember_profile(self, actor_url, profile_url):
        self.remembered[profile_url] = actor_url

    async def forget_profiles(self, actor_url):
        self.remembered = {known: owner for known, owner in self.remembered.items() if owner != actor_url}

    async def profiles_of(self, actor_url):
        return [known for known, owner in self.remembered.items() if owner == actor_url]

    async def links_of(self, actor_url):
        return list(self.links.get(actor_url, []))

    async def links_from_profile(self, profile_url):
        return [link
                for actor_url, links in self.links.items()
                if self.profiles.get(actor_url) == profile_url
                for link in links]

    async def record_verification(self,
                                  actor_url,
                                  link_url,
                                  state,
                                  checked_at,
                                  stable_since,
                                  last_modified,
                                  etag,
                                  content_hash):
        self.verifications[(actor_url, link_url)] = {"actor_url": actor_url,
                                                     "link_url": link_url,
                                                     "state": state,
                                                     "checked_at": checked_at,
                                                     "stable_since": stable_since,
                                                     "last_modified": last_modified,
                                                     "etag": etag,
                                                     "content_hash": content_hash}

    async def forget_verification(self, actor_url, link_url):
        self.verifications.pop((actor_url, link_url), None)

    async def verification(self, actor_url, link_url):
        return self.verifications.get((actor_url, link_url))

    async def orphaned(self):
        return [{"actor_url": row["actor_url"], "link_url": row["link_url"]}
                for row in self.verifications.values()
                if row["link_url"] not in self.links.get(row["actor_url"], [])]


@pytest.fixture
def component():
    with patch.dict(cfg,
                    {"min_wait": timedelta(days=1),
                     "max_wait": timedelta(days=30),
                     "ramp": timedelta(days=90),
                     "lease": 300.0,
                     "max_bytes": 8388608,
                     "sweep_interval": 3600.0},
                    clear=True):
        backup = storage_module._instance
        storage_module._instance = FakeStorage()

        yield storage_module._instance

        storage_module._instance = backup

