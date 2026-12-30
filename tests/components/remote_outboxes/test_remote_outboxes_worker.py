# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import pytest

from profed.components.remote_outboxes import fetch, worker


def public() -> str:
    return "https://www.w3.org/ns/activitystreams#Public"


def mia() -> str:
    return "https://masto.example/users/mia"


def now() -> datetime:
    return datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)


def days(number: float) -> timedelta:
    return timedelta(days=number)


def post(number: int, **more) -> fetch.Post:
    found = fetch.post_of({"id": f"{mia()}/statuses/{number}/activity",
                           "type": "Create",
                           "actor": mia(),
                           "to": [public()],
                           "object": {"id": f"{mia()}/statuses/{number}",
                                      "type": "Note",
                                      "attributedTo": mia(),
                                      "published": (now() - days(number)).isoformat(),
                                      "content": f"{number} days ago"},
                           **more},
                          mia())
    assert found is not None

    return found


def turn(since=now() - days(7), heard_at=now() - days(7)) -> dict:
    return {"actor_url": mia(),
            "outbox_url": f"{mia()}/outbox",
            "since": since,
            "heard_at": heard_at,
            "due_at": since + days(1)}


def wait_of(outcome) -> timedelta:
    assert outcome.next_due_at is not None

    return outcome.next_due_at - now()


def outbox(*posts, state="succeeded", retry_after=None):
    return patch.object(fetch, "posts_since", AsyncMock(return_value=fetch.Reading(state, list(posts), retry_after)))


@pytest.fixture
def followed(store):
    store.follows = {("alice", mia()): now() - days(100), ("bob", mia()): now() - days(3)}
    store.profiles = {"alice": {"id": "https://example.com/actors/alice",
                                "type": "Person",
                                "preferredUsername": "alice"}}

    return store


def handed_on(fake_bus) -> list[tuple[str, str]]:
    return [(message["payload"]["username"], message["payload"]["activity"]["object"]["content"])
            for message in fake_bus.topic("incoming_activities").published]


def knocks(fake_bus) -> int:
    return len(fake_bus.topic("deliveries").published)


async def test_everybody_gets_what_was_missed_since_they_follow_oldest_first(fake_bus, followed):
    with outbox(post(2), post(5)):
        await worker.look(turn(), now())

    assert handed_on(fake_bus) == [("alice", "5 days ago"), ("alice", "2 days ago"), ("bob", "2 days ago")]


async def test_what_somebody_has_already_is_not_handed_on_again(fake_bus, followed):
    followed.received = {("alice", f"{mia()}/statuses/2"), ("bob", f"{mia()}/statuses/5")}

    with outbox(post(2), post(5)):
        await worker.look(turn(), now())

    assert handed_on(fake_bus) == [("alice", "5 days ago"), ("bob", "2 days ago")]


async def test_reading_the_same_outbox_twice_hands_on_nothing_new(fake_bus, followed):
    with outbox(post(2)):
        await worker.look(turn(), now())
        await worker.look(turn(), now())

    assert handed_on(fake_bus) == [("alice", "2 days ago"), ("bob", "2 days ago")]


async def test_what_is_handed_on_looks_like_what_the_inbox_would_have_taken(fake_bus, followed):
    with outbox(post(5)):
        await worker.look(turn(), now())

    [message] = fake_bus.topic("incoming_activities").published
    assert (message["event_type"], message["object_id"]) == ("Create", f"{mia()}/statuses/5/activity")
    assert message["payload"]["activity"]["actor"] == mia()
    assert not {"type", "id"} & set(message["payload"]["activity"])


async def test_a_post_that_cannot_be_completed_reaches_nobody(fake_bus, followed):
    with outbox(post(5)), patch.object(fetch, "complete", AsyncMock(return_value=None)):
        outcome = await worker.look(turn(), now())

    assert (handed_on(fake_bus), knocks(fake_bus)) == ([], 0)
    assert wait_of(outcome) > days(1)


async def test_only_what_is_missing_is_completed(fake_bus, followed):
    followed.received = {("alice", f"{mia()}/statuses/5")}

    with outbox(post(5)), patch.object(fetch, "complete", AsyncMock()) as complete:
        await worker.look(turn(), now())

    assert complete.await_args_list == []


async def test_a_server_that_had_something_for_us_hears_from_us(fake_bus, followed):
    with outbox(post(5)):
        await worker.look(turn(), now())

    assert knocks(fake_bus) == 1


async def test_a_server_that_had_nothing_for_us_is_left_in_peace(fake_bus, followed):
    with outbox(), patch.object(worker, "knock", AsyncMock()) as knock:
        await worker.look(turn(), now())

    assert knock.await_args_list == []


@pytest.mark.parametrize("since, start", [(now() - days(7), now() - days(8)), (now() - days(60), now() - days(30))])
async def test_the_reading_starts_a_day_before_the_silence_but_not_too_far_back(fake_bus, followed, since, start):
    with outbox() as read:
        await worker.look(turn(since), now())

    assert [call.args for call in read.await_args_list] == [(mia(), f"{mia()}/outbox", start)]


async def test_who_is_quiet_for_longer_is_read_less_often(fake_bus, followed):
    async def wait(quiet: timedelta) -> timedelta:
        with outbox():
            return wait_of(await worker.look(turn(heard_at=now() - quiet), now()))

    assert [await wait(days(0)), await wait(days(45)), await wait(days(90)), await wait(days(400))] == [days(1),
                                                                                                        days(7.5),
                                                                                                        days(14),
                                                                                                        days(14)]


async def test_who_said_something_after_all_starts_from_the_beginning(fake_bus, followed):
    with outbox(post(5)):
        outcome = await worker.look(turn(heard_at=now() - days(400)), now())

    assert outcome.next_due_at == now() + days(1)


@pytest.mark.parametrize("state, learned", [("succeeded", {"looked_at": now().isoformat()}),
                                            ("not_found", {"looked_at": now().isoformat()}),
                                            ("failed", {}),
                                            ("tombstone", {})])
async def test_only_an_answer_covers_the_silence(fake_bus, followed, state, learned):
    with outbox(state=state, retry_after="60"):
        outcome = await worker.look(turn(), now())

    assert (outcome.state, outcome.learned, outcome.retry_after) == (state, learned, "60")
    assert (outcome.next_due_at is None) == (state == "tombstone")


async def test_an_outbox_nobody_can_reach_is_a_failure(fake_bus, followed):
    with patch.object(fetch, "posts_since", AsyncMock(side_effect=RuntimeError("boom"))):
        assert (await worker.look(turn(), now())).state == "failed"


def reported(fake_bus) -> list[str]:
    return [message["event_type"] for message in fake_bus.topic("remote_outbox_resolution").published]


async def test_a_silent_actor_is_claimed_read_and_reported(fake_bus, followed):
    followed.actors = {mia(): turn(datetime.now(timezone.utc) - days(7))}

    with outbox():
        await worker.step(mia(), asyncio.Queue())

    assert reported(fake_bus) == ["attempting", "succeeded"]
    assert fake_bus.topic("remote_outbox_resolution").published[1]["object_id"] == mia()


async def test_an_actor_who_is_not_due_yet_is_left_alone(fake_bus, followed):
    followed.actors = {mia(): turn(datetime.now(timezone.utc) - timedelta(hours=1))}

    with outbox() as read:
        await worker.step(mia(), asyncio.Queue())

    assert (reported(fake_bus), read.await_args_list) == ([], [])


async def test_only_one_instance_reads_an_outbox(fake_bus, followed):
    followed.actors = {mia(): turn(datetime.now(timezone.utc) - days(7))}

    with outbox() as read:
        await asyncio.gather(worker.step(mia(), asyncio.Queue()), worker.step(mia(), asyncio.Queue()))

    assert len(read.await_args_list) == 1


async def test_a_sweep_submits_who_is_due_and_forgets_what_is_too_old(fake_bus, followed):
    followed.actors = {mia(): turn(datetime.now(timezone.utc) - days(7)),
                       "https://masto.example/users/sam": turn(datetime.now(timezone.utc))}

    assert await worker.sweep() == 1
    assert (datetime.now(timezone.utc) - followed.kept_from[0]).days == 31

