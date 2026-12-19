# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime, timezone

import pytest

from profed.components.me_links import local_actors

from _fakes import configured


@pytest.fixture(autouse=True)
def instance():
    with configured({"profed": {"run": ""}, "web_server": {"domain": "profed.example"}}):
        yield


def message(sequence_id, event_type, name, payload):
    return (sequence_id, event_type, name, datetime(2026, 12, 19, tzinfo=timezone.utc), payload)


def described(name):
    return {"id": f"https://profed.example/actors/{name}",
            "preferredUsername": name,
            "attachment": [{"type": "PropertyValue", "name": "Website", "value": f"https://{name}.example/"}]}


async def test_the_links_of_persons_and_organizations_are_checked(fake_bus, component):
    fake_bus.topic("person").messages = [message(1, "created", "alice", described("alice"))]
    fake_bus.topic("organization_actors").messages = [message(1, "created", "amce_", described("amce_"))]

    await local_actors.handle_events()

    assert component.links == {"https://profed.example/actors/alice": ["https://alice.example/"],
                               "https://profed.example/actors/amce_": ["https://amce_.example/"]}
    assert component.profiles["https://profed.example/actors/amce_"] == "https://profed.example/@amce_"


async def test_a_deleted_organization_has_no_links_to_check(fake_bus, component):
    fake_bus.topic("organization_actors").messages = [message(1, "created", "amce_", described("amce_")),
                                                      message(2, "deleted", "amce_", {})]

    await local_actors.handle_events()

    assert component.links == {}

