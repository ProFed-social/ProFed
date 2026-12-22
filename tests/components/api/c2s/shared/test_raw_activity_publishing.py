# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from profed.models.activity_pub import LikeActivity
from profed.components.api.c2s.shared.activities import publish_activity, publish_raw_activity


def like() -> dict:
    return {"actor": "https://example.com/actors/amce_", "object": "https://remote.example/notes/7"}


def amce_claims() -> dict:
    return {"preferred_username": "amce_", "sub": "amce_", "person": "alice", "organization": "o1"}


async def test_an_activity_for_an_organization_records_the_person(fake_bus):
    await publish_raw_activity("Like", "https://example.com/actors/amce_#like/1", amce_claims(), like())

    assert fake_bus.topic("raw_activities").published == [{"event_type": "Like",
                                                           "object_id": "https://example.com/actors/amce_#like/1",
                                                           "payload": {"username": "amce_",
                                                                       "person": "alice",
                                                                       "activity": like()}}]


async def test_an_activity_for_oneself_records_nobody_else(fake_bus):
    await publish_raw_activity("Like",
                               "https://example.com/actors/alice#like/1",
                               {"preferred_username": "alice", "sub": "alice"},
                               like())

    assert fake_bus.topic("raw_activities").published[0]["payload"] == {"username": "alice", "activity": like()}


async def test_a_built_activity_names_its_verb_and_its_subject(fake_bus):
    await publish_activity(amce_claims(), LikeActivity(id="https://example.com/actors/amce_#like/1", **like()))

    [published] = fake_bus.topic("raw_activities").published
    assert (published["event_type"], published["object_id"], published["payload"]["person"]) == (
        "Like", "https://example.com/actors/amce_#like/1", "alice")
    assert {key: published["payload"]["activity"][key] for key in like()} == like()
    assert not {"id", "type"} & published["payload"]["activity"].keys()

