# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest
from unittest.mock import patch
from profed.components.api.c2s.shared.known_servers import service
from profed.components.api.c2s.shared.known_servers import storage as storage_module


LOCAL = "https://example.com/actors/alice"

REMOTE = "https://Pleroma.Test/users/bob"


class FakeStorage:
    def __init__(self, support=None, software=None):
        self.support = support
        self.software = software or {}
        self.asked = []

    async def support_of(self, host):
        self.asked.append(host)
        return self.support

    async def software_of(self, hosts):
        self.asked.append(list(hosts))
        return {host: self.software[host] for host in hosts if host in self.software}


@pytest.fixture
def fake_storage():
    backup = storage_module._instance

    def _use(support=None, software=None):
        storage_module._instance = FakeStorage(support, software)
        return storage_module._instance

    yield _use
    storage_module._instance = backup


def _domain():
    return patch("profed.components.api.c2s.shared.known_servers.service.is_local_url",
                 new=lambda url: url.startswith("https://example.com/"))


@pytest.mark.asyncio
async def test_a_local_author_is_never_asked_about(fake_bus, fake_storage):
    store = fake_storage()

    with _domain():
        assert await service.understands_reactions(LOCAL) is True

    assert store.asked == []
    assert fake_bus.topic("known_servers").published == []


@pytest.mark.asyncio
async def test_our_own_instance_actor_is_never_asked_about(fake_bus, fake_storage):
    store = fake_storage()

    with _domain():
        assert await service.understands_reactions("https://example.com/actor") is True

    assert store.asked == []
    assert fake_bus.topic("known_servers").published == []


@pytest.mark.asyncio
async def test_a_supporting_host_takes_the_reaction(fake_bus, fake_storage):
    fake_storage(support=True)

    with _domain():
        assert await service.understands_reactions(REMOTE) is True

    assert fake_bus.topic("known_servers").published == []


@pytest.mark.asyncio
async def test_a_host_without_support_is_not_asked_again(fake_bus, fake_storage):
    fake_storage(support=False)

    with _domain():
        assert await service.understands_reactions(REMOTE) is False

    assert fake_bus.topic("known_servers").published == []


@pytest.mark.asyncio
async def test_an_unknown_host_is_discovered_and_falls_back(fake_bus, fake_storage):
    store = fake_storage(support=None)

    with _domain():
        assert await service.understands_reactions(REMOTE) is False

    assert store.asked == ["pleroma.test"]
    published = fake_bus.topic("known_servers").published
    assert [(message["event_type"], message["object_id"]) for message in published] == [("discovered", "pleroma.test")]


@pytest.mark.asyncio
async def test_the_same_host_is_discovered_only_once_per_window(fake_bus, fake_storage):
    fake_storage(support=None)

    with _domain():
        await service.understands_reactions(REMOTE)
        await service.understands_reactions(REMOTE)

    assert len(fake_bus.topic("known_servers").published) == 1


@pytest.mark.asyncio
async def test_an_unusable_actor_url_discovers_nothing(fake_bus, fake_storage):
    store = fake_storage(support=None)

    with _domain():
        assert await service.understands_reactions("not a url") is False

    assert store.asked == []
    assert fake_bus.topic("known_servers").published == []


def _here():
    return patch("profed.components.api.c2s.shared.known_servers.service.domain", new=lambda: "example.com")


@pytest.mark.asyncio
async def test_the_software_of_known_hosts_is_answered(fake_bus, fake_storage):
    fake_storage(software={"git.test": "forgejo", "blog.test": None})

    with _here():
        assert await service.software_of(["git.test", "blog.test"]) == {"git.test": "forgejo", "blog.test": None}

    assert fake_bus.topic("known_servers").published == []


@pytest.mark.asyncio
async def test_unknown_hosts_are_discovered(fake_bus, fake_storage):
    fake_storage(software={"git.test": "forgejo"})

    with _here():
        assert await service.software_of(["git.test", "new.test"]) == {"git.test": "forgejo"}

    assert [(message["event_type"], message["object_id"])
            for message in fake_bus.topic("known_servers").published] == [("discovered", "new.test")]


@pytest.mark.asyncio
async def test_our_own_host_runs_profed_without_asking(fake_bus, fake_storage):
    store = fake_storage()

    with _here():
        assert await service.software_of(["example.com"]) == {"example.com": "profed"}

    assert (store.asked, fake_bus.topic("known_servers").published) == ([], [])


@pytest.mark.asyncio
async def test_no_hosts_ask_nothing(fake_bus, fake_storage):
    store = fake_storage()

    with _here():
        assert await service.software_of([]) == {}

    assert store.asked == []

