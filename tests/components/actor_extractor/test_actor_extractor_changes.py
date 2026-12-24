# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock

import pytest

from profed.components.actor_extractor import changes
from profed.components.actor_extractor import storage as storage_module


@pytest.fixture(autouse=True)
def known(monkeypatch):
    urls = {"https://a.test/users/17"}
    store = AsyncMock(unknown_urls=AsyncMock(side_effect=lambda asked: [url for url in asked if url not in urls]))
    monkeypatch.setattr(storage_module, "storage", AsyncMock(return_value=store))
    return urls


def at():
    return datetime(2026, 12, 23, 12, tzinfo=timezone.utc)


def update(sequence_id, name="new", username="alice", actor="https://a.test/users/17", emitted_at=None, **changed):
    return (sequence_id,
            "Update",
            "https://a.test/users/17#update",
            emitted_at or at(),
            {"username": username,
             "activity": {"actor": actor, "object": {"id": actor, "type": "Person", "preferredUsername": name},
                          **changed}})


async def reported(fake_bus, *messages):
    fake_bus.topic("incoming_activities").messages = list(messages)
    await changes.handle_events()
    return [(event["event_type"], event["object_id"]) for event in fake_bus.topic("unknown_actors").published]


async def test_a_changed_actor_is_reported(fake_bus):
    assert await reported(fake_bus, update(1)) == [("changed_url", "https://a.test/users/17")]


async def test_one_update_for_many_inboxes_is_reported_once(fake_bus):
    assert len(await reported(fake_bus, *(update(n, username=f"user{n}") for n in range(1, 6)))) == 1


async def test_a_second_change_is_reported_even_under_the_same_activity_id(fake_bus):
    assert len(await reported(fake_bus, update(1, "new"), update(2, "newer"))) == 2


async def test_a_change_back_is_reported_later_on(fake_bus):
    later = at() + timedelta(hours=1)

    assert len(await reported(fake_bus, update(1, "new"), update(2, "new", emitted_at=later))) == 2


async def test_an_unknown_actor_is_left_to_its_discovery(fake_bus, known):
    known.clear()

    assert await reported(fake_bus, update(1)) == []


async def test_an_actor_of_ours_is_not_reported(fake_bus, known):
    known.add("https://example.com/actors/alice")

    assert await reported(fake_bus, update(1, actor="https://example.com/actors/alice")) == []


async def test_a_changed_post_is_no_changed_actor(fake_bus):
    assert await reported(fake_bus, update(1, object={"id": "https://a.test/notes/1", "type": "Note"})) == []


def move(sequence_id, username="alice", **changed):
    return (sequence_id,
            "Move",
            "https://a.test/users/17#moves/1",
            at(),
            {"username": username,
             "activity": {"actor": "https://a.test/users/17",
                          "object": "https://a.test/users/17",
                          "target": "https://b.test/users/3",
                          **changed}})


async def test_both_ends_of_a_move_are_looked_at_again(fake_bus):
    assert await reported(fake_bus, move(1)) == [("changed_url", "https://a.test/users/17"),
                                                 ("changed_url", "https://b.test/users/3")]


async def test_one_move_for_many_inboxes_is_reported_once(fake_bus):
    assert len(await reported(fake_bus, *(move(n, username=f"user{n}") for n in range(1, 6)))) == 2


async def test_a_move_of_somebody_unknown_is_not_followed_up(fake_bus, known):
    known.clear()

    assert await reported(fake_bus, move(1)) == []


async def test_a_move_to_one_of_ours_asks_only_the_other_server(fake_bus):
    assert await reported(fake_bus, move(1, target="https://example.com/actors/alice")) == [
        ("changed_url", "https://a.test/users/17")]


async def test_a_move_on_behalf_of_somebody_else_is_ignored(fake_bus):
    assert await reported(fake_bus, move(1, object="https://a.test/users/18")) == []

