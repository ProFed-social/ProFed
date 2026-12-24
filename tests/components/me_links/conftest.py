# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest
from datetime import timedelta
from profed.components.me_links import storage as storage_module
from profed.components.me_links import worker


CONFIG = {"min_wait": timedelta(days=1),
          "max_wait": timedelta(days=30),
          "ramp": timedelta(days=90),
          "lease": 300.0,
          "max_bytes": 8388608}


class FakeStorage:
    def __init__(self):
        self.links = {}
        self.profiles = {}
        self.remembered = {}
        self.verifications = {}
        self.claims = {}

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

    async def record_resolution(self, actor_url, link_url, cycle, attempt, state, logged_at, next_due_at):
        def of_the_cycle():
            known = self.claims.get((actor_url, link_url)) or {}
            return known if known.get("cycle") == cycle else {}

        def times(before, started, settled):
            return {"first_attempt_at": before.get("first_attempt_at") or started,
                    "attempted_at": started or before.get("attempted_at"),
                    "settled_at": settled or before.get("settled_at"),
                    "next_due_at": next_due_at or before.get("next_due_at")}

        self.claims[(actor_url, link_url)] = {"actor_url": actor_url,
                                              "link_url": link_url,
                                              "cycle": cycle,
                                              "attempt": attempt,
                                              "state": state,
                                              **times(of_the_cycle(),
                                                      logged_at if state == "attempting" else None,
                                                      None if state == "attempting" else logged_at)}

    async def claim_of(self, actor_url, link_url):
        return self.claims.get((actor_url, link_url))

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

    async def due(self, now, lease):
        def waiting(claim):
            return (claim["attempted_at"] > now - lease
                    if claim["state"] == "attempting" else
                    (claim["next_due_at"] or now) > now)

        return [{"actor_url": actor_url, "profile_url": self.profiles.get(actor_url), "link_url": link_url}
                for actor_url, urls in self.links.items()
                for link_url in urls
                if self.claims.get((actor_url, link_url)) is None or not waiting(self.claims[(actor_url, link_url)])]


class FakeWorkers:
    def __init__(self):
        self.submitted = []
        self.items = []

    def submit(self, key, item=None):
        self.submitted.append(key)
        self.items.append(item)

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

