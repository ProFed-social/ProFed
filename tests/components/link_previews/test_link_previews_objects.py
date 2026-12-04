# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest
from datetime import datetime, timezone
from profed.components.link_previews import objects
from profed.components.link_previews import storage as storage_module


NOTE = "https://remote.example/notes/7"

LINK = "https://news.example/a"

OTHER = "https://news.example/b"

EMITTED = datetime(2026, 5, 1, tzinfo=timezone.utc)


class FakeStorage:
    def __init__(self):
        self.links = {}

    async def replace_links(self, object_url, link_urls):
        self.links[object_url] = list(link_urls)

    async def forget_object(self, object_url):
        self.links.pop(object_url, None)


@pytest.fixture
def store():
    backup = storage_module._instance
    storage_module._instance = FakeStorage()

    yield storage_module._instance

    storage_module._instance = backup


def _note(*hrefs):
    return {"id": NOTE,
            "type": "Note",
            "attachment": [{"type": "Link", "href": href} for href in hrefs]}


def _payload(obj):
    return {"username": "alice", "activity": {"id": f"{NOTE}#create", "type": "Create", "object": obj}}


def _message(event_type, payload):
    return (1, event_type, f"{NOTE}#act", EMITTED, payload)


@pytest.mark.asyncio
async def test_a_create_on_activities_stores_the_links_of_its_object(fake_bus, store):
    fake_bus.topic("activities").messages = [_message("Create", _payload(_note(LINK, OTHER)))]

    await objects.own_rebuild()

    assert store.links == {NOTE: [LINK, OTHER]}


@pytest.mark.asyncio
async def test_a_create_on_resolved_activities_stores_the_links_of_its_object(fake_bus, store):
    fake_bus.topic("resolved_activities").messages = [_message("Create", _payload(_note(LINK)))]

    await objects.incoming_rebuild()

    assert store.links == {NOTE: [LINK]}


@pytest.mark.asyncio
async def test_the_two_projections_read_their_own_topic_only(fake_bus, store):
    fake_bus.topic("resolved_activities").messages = [_message("Create", _payload(_note(LINK)))]

    await objects.own_rebuild()

    assert store.links == {}


@pytest.mark.asyncio
async def test_an_update_replaces_the_link_set(store):
    await objects.remember_links(NOTE, _payload(_note(LINK, OTHER)))
    await objects.remember_links(NOTE, _payload(_note(OTHER)))

    assert store.links == {NOTE: [OTHER]}


@pytest.mark.asyncio
async def test_an_update_without_links_empties_the_set(store):
    await objects.remember_links(NOTE, _payload(_note(LINK)))
    await objects.remember_links(NOTE, _payload({"id": NOTE, "type": "Note"}))

    assert store.links == {NOTE: []}


@pytest.mark.asyncio
async def test_a_delete_forgets_the_object(store):
    await objects.remember_links(NOTE, _payload(_note(LINK)))
    await objects.forget_links(NOTE, _payload(NOTE))

    assert store.links == {}


@pytest.mark.asyncio
async def test_a_delete_of_a_tombstone_forgets_the_object(store):
    await objects.remember_links(NOTE, _payload(_note(LINK)))
    await objects.forget_links(NOTE, _payload({"id": NOTE, "type": "Tombstone"}))

    assert store.links == {}


@pytest.mark.asyncio
async def test_an_activity_that_only_references_its_object_leaves_the_links_alone(store):
    await objects.remember_links(NOTE, _payload(_note(LINK)))
    await objects.remember_links(NOTE, _payload(NOTE))

    assert store.links == {NOTE: [LINK]}


@pytest.mark.asyncio
async def test_an_object_without_an_id_is_not_stored(store):
    await objects.remember_links(NOTE, _payload({"type": "Note", "attachment": [{"type": "Link", "href": LINK}]}))

    assert store.links == {}


@pytest.mark.asyncio
async def test_a_delete_on_activities_forgets_the_object(fake_bus, store):
    store.links[NOTE] = [LINK]
    fake_bus.topic("activities").messages = [_message("Delete", _payload(NOTE))]

    await objects.own_rebuild()

    assert store.links == {}


@pytest.mark.asyncio
async def test_an_announce_is_not_dispatched(fake_bus, store):
    fake_bus.topic("activities").messages = [_message("Announce", _payload(_note(LINK)))]

    await objects.own_rebuild()

    assert store.links == {}


@pytest.mark.asyncio
async def test_a_reaction_is_not_dispatched(fake_bus, store):
    fake_bus.topic("activities").messages = [_message("Like", _payload(_note(LINK)))]

    await objects.own_rebuild()

    assert store.links == {}


@pytest.mark.asyncio
async def test_an_event_the_topic_rejects_is_not_dispatched(fake_bus, store):
    fake_bus.topic("activities").messages = [_message("Create", {"activity": {"object": _note(LINK)}})]

    await objects.own_rebuild()

    assert store.links == {}

