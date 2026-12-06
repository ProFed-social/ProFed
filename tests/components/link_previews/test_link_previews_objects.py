# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest
from datetime import datetime, timezone
from profed.components.link_previews import objects


NOTE = "https://remote.example/notes/7"

LINK = "https://news.example/a"

OTHER = "https://news.example/b"

EMITTED = datetime(2026, 5, 1, tzinfo=timezone.utc)


def a_note(*hrefs):
    return {"id": NOTE,
            "type": "Note",
            "attachment": [{"type": "Link", "href": href} for href in hrefs]}


def a_payload(obj):
    return {"username": "alice", "activity": {"id": f"{NOTE}#create", "type": "Create", "object": obj}}


def a_message(event_type, payload):
    return (1, event_type, f"{NOTE}#act", EMITTED, payload)


@pytest.mark.asyncio
async def test_a_create_on_activities_stores_the_links_of_its_object(fake_bus, component):
    fake_bus.topic("activities").messages = [a_message("Create", a_payload(a_note(LINK, OTHER)))]

    await objects.own_rebuild()

    assert component.links == {NOTE: [LINK, OTHER]}


@pytest.mark.asyncio
async def test_a_create_on_resolved_activities_stores_the_links_of_its_object(fake_bus, component):
    fake_bus.topic("resolved_activities").messages = [a_message("Create", a_payload(a_note(LINK)))]

    await objects.incoming_rebuild()

    assert component.links == {NOTE: [LINK]}


@pytest.mark.asyncio
async def test_the_two_projections_read_their_own_topic_only(fake_bus, component):
    fake_bus.topic("resolved_activities").messages = [a_message("Create", a_payload(a_note(LINK)))]

    await objects.own_rebuild()

    assert component.links == {}


@pytest.mark.asyncio
async def test_an_update_replaces_the_link_set(component):
    await objects.remember_links(NOTE, a_payload(a_note(LINK, OTHER)))
    await objects.remember_links(NOTE, a_payload(a_note(OTHER)))

    assert component.links == {NOTE: [OTHER]}


@pytest.mark.asyncio
async def test_an_update_without_links_empties_the_set(component):
    await objects.remember_links(NOTE, a_payload(a_note(LINK)))
    await objects.remember_links(NOTE, a_payload({"id": NOTE, "type": "Note"}))

    assert component.links == {NOTE: []}


@pytest.mark.asyncio
async def test_a_delete_forgets_the_object(component):
    await objects.remember_links(NOTE, a_payload(a_note(LINK)))
    await objects.forget_links(NOTE, a_payload(NOTE))

    assert component.links == {}


@pytest.mark.asyncio
async def test_a_delete_of_a_tombstone_forgets_the_object(component):
    await objects.remember_links(NOTE, a_payload(a_note(LINK)))
    await objects.forget_links(NOTE, a_payload({"id": NOTE, "type": "Tombstone"}))

    assert component.links == {}


@pytest.mark.asyncio
async def test_an_activity_that_only_references_its_object_leaves_the_links_alone(component):
    await objects.remember_links(NOTE, a_payload(a_note(LINK)))
    await objects.remember_links(NOTE, a_payload(NOTE))

    assert component.links == {NOTE: [LINK]}


@pytest.mark.asyncio
async def test_an_object_without_an_id_is_not_stored(component):
    await objects.remember_links(NOTE, a_payload({"type": "Note", "attachment": [{"type": "Link", "href": LINK}]}))

    assert component.links == {}


@pytest.mark.asyncio
async def test_a_delete_on_activities_forgets_the_object(fake_bus, component):
    component.links[NOTE] = [LINK]
    fake_bus.topic("activities").messages = [a_message("Delete", a_payload(NOTE))]

    await objects.own_rebuild()

    assert component.links == {}


@pytest.mark.asyncio
async def test_an_announce_is_not_dispatched(fake_bus, component):
    fake_bus.topic("activities").messages = [a_message("Announce", a_payload(a_note(LINK)))]

    await objects.own_rebuild()

    assert component.links == {}


@pytest.mark.asyncio
async def test_a_reaction_is_not_dispatched(fake_bus, component):
    fake_bus.topic("activities").messages = [a_message("Like", a_payload(a_note(LINK)))]

    await objects.own_rebuild()

    assert component.links == {}


@pytest.mark.asyncio
async def test_an_event_the_topic_rejects_is_not_dispatched(fake_bus, component):
    fake_bus.topic("activities").messages = [a_message("Create", {"activity": {"object": a_note(LINK)}})]

    await objects.own_rebuild()

    assert component.links == {}

