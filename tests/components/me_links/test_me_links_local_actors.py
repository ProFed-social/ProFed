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


def described(name, username=None):
    return {"id": f"https://profed.example/actors/{username or name}",
            "url": f"https://profed.example/@{name}",
            "preferredUsername": name,
            "attachment": [{"type": "PropertyValue", "name": "Website", "value": f"https://{name}.example/"}]}


async def test_the_links_of_persons_and_organizations_are_checked(fake_bus, component):
    fake_bus.topic("person").messages = [message(1, "created", "alice", described("alice"))]
    fake_bus.topic("organization_actors").messages = [message(1, "created", "4f2a_", described("amce_", "4f2a_"))]

    await local_actors.rebuild()

    assert component.links == {"https://profed.example/actors/alice": ["https://alice.example/"],
                               "https://profed.example/actors/4f2a_": ["https://amce_.example/"]}
    assert component.profiles["https://profed.example/actors/4f2a_"] == "https://profed.example/@amce_"


async def test_a_deleted_organization_has_no_links_to_check(fake_bus, component):
    fake_bus.topic("organization_actors").messages = [message(1, "created", "4f2a_", described("amce_", "4f2a_")),
                                                      message(2, "deleted", "4f2a_", {})]

    await local_actors.rebuild()

    assert component.links == {}


async def test_an_actor_without_a_page_of_its_own_is_linked_by_its_name(fake_bus, component):
    fake_bus.topic("person").messages = [message(1, "created", "alice", {**described("alice"), "url": None})]

    await local_actors.rebuild()

    assert component.profiles["https://profed.example/actors/alice"] == "https://profed.example/@alice"


async def test_the_former_pages_of_an_organization_are_remembered(fake_bus, component):
    fake_bus.topic("organization_actors").messages = [message(1, "created", "4f2a_", described("amce_", "4f2a_")),
                                                      message(2, "updated", "4f2a_", described("acme_", "4f2a_"))]

    await local_actors.rebuild()

    assert component.profiles["https://profed.example/actors/4f2a_"] == "https://profed.example/@acme_"
    assert component.remembered == {"https://profed.example/@amce_": "https://profed.example/actors/4f2a_",
                                    "https://profed.example/@acme_": "https://profed.example/actors/4f2a_"}


async def test_the_pages_of_a_deleted_organization_are_forgotten(fake_bus, component):
    fake_bus.topic("organization_actors").messages = [message(1, "created", "4f2a_", described("amce_", "4f2a_")),
                                                      message(2, "created", "9c1b_", described("beta_", "9c1b_")),
                                                      message(3, "deleted", "4f2a_", {})]

    await local_actors.rebuild()

    assert component.remembered == {"https://profed.example/@beta_": "https://profed.example/actors/9c1b_"}

