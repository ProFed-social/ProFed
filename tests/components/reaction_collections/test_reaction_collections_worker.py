# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio
import pytest
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, Mock, patch
from profed.components.reaction_collections import worker


NOTE = "https://remote.example/notes/7"

REACTIONS = f"{NOTE}/emojiReactions"

SECOND = f"{REACTIONS}?page=true&before=1"

NOW = datetime(2026, 9, 15, 12, 0, tzinfo=timezone.utc)


def _like(n, **rest):
    return {"id": f"https://r.example/users/bob#react/{n}",
            "type": "Like",
            "actor": "https://r.example/users/bob",
            "object": NOTE,
            "content": "🎉",
            **rest}


def _reported(fake_bus):
    return [(message["event_type"], message["payload"])
            for message in fake_bus.topic("reactions_resolution").published]


def _handed_on(fake_bus):
    return [message["object_id"] for message in fake_bus.topic("incoming_activities").published]


def _documents(pages):
    async def _get(url):
        return ("succeeded", pages[url], None)

    return patch.object(worker, "document_at", AsyncMock(side_effect=_get))


def _one_like():
    return _documents({REACTIONS: {"totalItems": 1, "orderedItems": [_like(1)]}})


def _answer(state, retry_after=None):
    return patch.object(worker, "document_at", AsyncMock(return_value=(state, {}, retry_after)))


async def _look():
    return await worker.look({"object_url": NOTE, "collection_url": REACTIONS}, NOW)


def test_the_message_id_follows_the_reaction_url():
    assert worker.message_id_of("https://r/1") == worker.message_id_of("https://r/1")
    assert worker.message_id_of("https://r/1") != worker.message_id_of("https://r/2")


async def test_the_reactions_of_a_collection_are_handed_on(fake_bus, store):
    with _documents({REACTIONS: {"totalItems": 2, "orderedItems": [_like(1), _like(2)]}}):
        await _look()

    assert _handed_on(fake_bus) == [_like(1)["id"], _like(2)["id"]]
    assert fake_bus.topic("incoming_activities").published[0]["payload"]["activity"]["content"] == "🎉"


async def test_what_is_not_a_reaction_on_this_object_is_not_handed_on(fake_bus, store):
    foreign = _like(3, object="https://elsewhere.example/notes/1")

    with _documents({REACTIONS: {"totalItems": 3, "orderedItems": [_like(1), foreign, _like(2, type="Announce")]}}):
        await _look()

    assert _handed_on(fake_bus) == [_like(1)["id"]]


async def test_a_collection_that_is_not_there_is_looked_for_again(fake_bus, store):
    with _answer("not_found"):
        outcome = await _look()

    assert (outcome.state, outcome.next_due_at) == ("not_found", NOW + timedelta(hours=1))


async def test_a_collection_that_is_gone_is_never_looked_at_again(fake_bus, store):
    with _answer("tombstone"):
        outcome = await _look()

    assert (outcome.state, outcome.next_due_at) == ("tombstone", None)


async def test_a_refused_collection_is_a_failure_and_passes_on_the_pause_the_server_asks_for(fake_bus, store):
    with _answer("failed", retry_after="3600"):
        outcome = await _look()

    assert (outcome.state, outcome.retry_after) == ("failed", "3600")


async def test_a_page_that_disappears_in_the_middle_lets_the_round_try_again(fake_bus, store):
    async def _get(url):
        return (("succeeded", {"totalItems": 9, "first": {"orderedItems": [_like(1)], "next": SECOND}}, None)
                if url == REACTIONS else
                ("not_found", {}, None))

    with patch.object(worker, "document_at", AsyncMock(side_effect=_get)):
        outcome = await _look()

    assert (outcome.state, _handed_on(fake_bus)) == ("failed", [_like(1)["id"]])


async def test_a_collection_nobody_can_reach_is_a_failure(fake_bus, store):
    with patch.object(worker, "document_at", AsyncMock(side_effect=RuntimeError("boom"))):
        outcome = await _look()

    assert outcome.state == "failed"


async def test_reading_follows_the_next_page(fake_bus, store):
    with _documents({REACTIONS: {"totalItems": 2, "first": {"orderedItems": [_like(2)], "next": SECOND}},
                     SECOND: {"orderedItems": [_like(1)]}}):
        await _look()

    assert _handed_on(fake_bus) == [_like(2)["id"], _like(1)["id"]]


async def test_reading_stops_when_the_announced_total_is_reached(fake_bus, store):
    with _documents({REACTIONS: {"totalItems": 1, "first": {"orderedItems": [_like(1)], "next": SECOND}},
                     SECOND: {"orderedItems": [_like(2)]}}) as asked:
        await _look()

    assert _handed_on(fake_bus) == [_like(1)["id"]]
    assert [call.args[0] for call in asked.await_args_list] == [REACTIONS]


async def test_reading_stops_at_the_configured_number_of_pages(fake_bus, store):
    endless = {"orderedItems": [_like(1)], "next": SECOND}

    with (patch.dict(worker.cfg, {"max_pages": 3}),
          _documents({REACTIONS: {"first": endless}, SECOND: endless}) as asked):
        await _look()

    assert len(asked.await_args_list) == 3


def test_what_was_read_is_summed_up_in_a_digest():
    assert worker.digest_of(["https://r/2", "https://r/1"]) == worker.digest_of(["https://r/1", "https://r/2"])
    assert worker.digest_of(["https://r/1"]) != worker.digest_of(["https://r/1", "https://r/2"])


async def test_a_look_reports_what_it_saw(fake_bus, store):
    with _one_like():
        outcome = await _look()

    assert outcome.learned == {"stable_since": NOW.isoformat(), "content_hash": worker.digest_of([_like(1)["id"]])}


async def test_a_collection_that_did_not_change_keeps_the_moment_it_became_stable(fake_bus, store):
    await store.record_reading(NOTE, NOW - timedelta(days=10), worker.digest_of([_like(1)["id"]]))

    with _one_like():
        outcome = await _look()

    assert outcome.learned["stable_since"] == (NOW - timedelta(days=10)).isoformat()


async def test_a_collection_that_changed_becomes_stable_now(fake_bus, store):
    await store.record_reading(NOTE, NOW - timedelta(days=10), "something-else")

    with _one_like():
        outcome = await _look()

    assert outcome.learned["stable_since"] == NOW.isoformat()


async def test_a_look_that_failed_keeps_what_was_seen_before(fake_bus, store):
    await store.record_reading(NOTE, NOW - timedelta(days=10), "cafe")

    with _answer("failed"):
        outcome = await _look()

    assert outcome.learned == {"stable_since": (NOW - timedelta(days=10)).isoformat(), "content_hash": "cafe"}


@pytest.mark.parametrize("quiet_for, wait", [(timedelta(0), timedelta(hours=1)),
                                             (timedelta(days=90), timedelta(days=30)),
                                             (timedelta(days=900), timedelta(days=30))])
async def test_what_has_been_quiet_for_longer_is_looked_at_less_often(fake_bus, store, quiet_for, wait):
    await store.record_reading(NOTE, NOW - quiet_for, worker.digest_of([_like(1)["id"]]))

    with _one_like():
        outcome = await _look()

    assert outcome.next_due_at == NOW + wait


async def test_an_object_is_claimed_read_and_reported(fake_bus, store):
    await store.remember(NOTE, REACTIONS)

    with _one_like():
        await worker.step(NOTE, asyncio.Queue())

    assert [state for state, _ in _reported(fake_bus)] == ["attempting", "succeeded"]
    assert all(payload["object_url"] == NOTE for _, payload in _reported(fake_bus))
    assert _reported(fake_bus)[1][1]["content_hash"] == worker.digest_of([_like(1)["id"]])


async def test_only_one_instance_wins_a_claim(fake_bus, store):
    await store.remember(NOTE, REACTIONS)

    with _one_like() as asked:
        await worker.step(NOTE, asyncio.Queue())
        await worker.step(NOTE, asyncio.Queue())

    assert len(asked.await_args_list) == 1


async def test_an_object_whose_collection_is_gone_is_not_read(fake_bus, store):
    with _one_like() as asked:
        await worker.step(NOTE, asyncio.Queue())

    assert (asked.await_args_list, _reported(fake_bus)) == ([], [])


@pytest.mark.parametrize("body, state, document", [({"totalItems": 1}, "succeeded", {"totalItems": 1}),
                                                   (["x"], "succeeded", {}),
                                                   ("x", "succeeded", {})])
async def test_a_collection_is_an_object(body, state, document):
    response = Mock(is_success=True, json=Mock(return_value=body))

    with patch.object(worker, "HttpClient", Mock(return_value=Mock(get=AsyncMock(return_value=response)))):
        assert await worker.document_at(REACTIONS) == (state, document, None)


async def test_a_collection_nobody_can_read_is_a_failure():
    response = Mock(is_success=True, json=Mock(side_effect=ValueError()))

    with patch.object(worker, "HttpClient", Mock(return_value=Mock(get=AsyncMock(return_value=response)))):
        assert await worker.document_at(REACTIONS) == ("failed", {}, None)


async def test_a_collection_is_asked_for_in_the_language_of_the_fediverse():
    get = AsyncMock(return_value=Mock(is_success=True, json=Mock(return_value={})))

    with patch.object(worker, "HttpClient", Mock(return_value=Mock(get=get))):
        await worker.document_at(REACTIONS)

    assert get.await_args.kwargs["headers"] == {"Accept": "application/activity+json"}


async def test_a_reaction_is_handed_on_in_its_canonical_form(fake_bus):
    await worker.hand_on({"id": "https://a.test/likes/1",
                          "type": "Like",
                          "actor": "https://a.test/users/1",
                          "object": "https://a.test/notes/1",
                          "content": 17})

    [event] = fake_bus.topic("incoming_activities").published
    assert (event["event_type"], event["object_id"]) == ("Like", "https://a.test/likes/1")
    assert event["payload"] == {"username": "",
                                "activity": {"actor": "https://a.test/users/1", "object": "https://a.test/notes/1"}}

