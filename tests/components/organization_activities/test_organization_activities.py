# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime, timezone

import pytest

from profed.components import organization_activities
from profed.core.message_bus.source_key import source_key

from _fakes import configured


@pytest.fixture(autouse=True)
def instance():
    with configured({"profed": {"run": ""}, "web_server": {"domain": "profed.example"}}):
        yield


def actor(handle="amce_"):
    return {"id": f"https://profed.example/actors/{handle}",
            "type": "Organization",
            "preferredUsername": handle,
            "name": "AMCE Solutions",
            "inbox": f"https://profed.example/actors/{handle}/inbox",
            "outbox": f"https://profed.example/actors/{handle}/outbox"}


def message(sequence_id, event_type, handle, payload):
    return (sequence_id, event_type, handle, datetime(2026, 12, 19, tzinfo=timezone.utc), payload)


async def activities_for(fake_bus, *messages):
    fake_bus.topic("organization_actors").messages = list(messages)
    await organization_activities.handle_organization_events()
    return fake_bus.topic("raw_activities").published


async def test_a_new_organization_is_created_in_its_own_name(fake_bus):
    [event] = await activities_for(fake_bus, message(1, "created", "amce_", actor()))

    assert (event["event_type"], event["object_id"]) == ("Create", "https://profed.example/actors/amce_#create")
    assert event["payload"]["username"] == "amce_"
    assert event["payload"]["activity"]["actor"] == "https://profed.example/actors/amce_"
    assert event["payload"]["activity"]["object"]["type"] == "Organization"


async def test_an_edited_organization_is_updated(fake_bus):
    [event] = await activities_for(fake_bus, message(1, "updated", "amce_", actor()))

    assert (event["event_type"], event["object_id"]) == ("Update", "https://profed.example/actors/amce_#update")


async def test_a_deleted_organization_deletes_itself(fake_bus):
    [event] = await activities_for(fake_bus, message(1, "deleted", "press.amce_", {}))

    assert event["event_type"] == "Delete"
    assert (event["payload"]["activity"]["actor"], event["payload"]["activity"]["object"]) == (
        "https://profed.example/actors/press.amce_",
        "https://profed.example/actors/press.amce_")


async def test_the_activities_keep_their_place_in_the_organization_actors(fake_bus):
    await activities_for(fake_bus, message(4, "created", "amce_", actor()))

    assert source_key("organization_actors").message_id(4) in fake_bus.topic("raw_activities")._published_ids


async def test_the_component_starts_ready(fake_bus):
    reported = []

    await organization_activities.OrganizationActivities({}, lambda: reported.append("ready"))

    assert reported == ["ready"]

