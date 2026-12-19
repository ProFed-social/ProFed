# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest

from profed.topics import names, organization_actors
from profed.topics.organization_actors_topic import (validate_organization_actors_event,
                                                     validate_organization_actors_snapshot_item)


def actor(handle="amce_"):
    return {"id": f"https://profed.example/actors/{handle}", "type": "Organization", "preferredUsername": handle}


def test_the_topic_is_registered():
    assert organization_actors["name"] in names()


def test_the_topic_declares_its_verbs():
    assert organization_actors["verbs"] == {"created", "updated", "deleted"}


@pytest.mark.parametrize("verb", ["created", "updated"])
@pytest.mark.parametrize("handle", ["amce_", "press.amce_", "mod_"])
def test_an_organization_is_described(verb, handle):
    assert validate_organization_actors_event(verb, actor(handle)) == actor(handle)


@pytest.mark.parametrize("payload", [actor("alice"), {"type": "Organization"}, {"preferredUsername": 7}, "amce_", None])
def test_anything_but_an_organization_is_dropped(payload):
    assert validate_organization_actors_event("created", payload) is None


def test_a_deletion_carries_nothing():
    assert validate_organization_actors_event("deleted", {}) == {}


def test_a_deletion_with_content_is_dropped():
    assert validate_organization_actors_event("deleted", actor()) is None


def test_an_unknown_verb_is_dropped():
    assert validate_organization_actors_event("moved", actor()) is None


def test_a_snapshot_item_is_an_organization():
    assert (validate_organization_actors_snapshot_item(actor()),
            validate_organization_actors_snapshot_item(actor("alice"))) == (actor(), None)

