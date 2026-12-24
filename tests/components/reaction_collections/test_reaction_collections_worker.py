# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio
import pytest
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, Mock, patch
from profed.components.reaction_collections import storage as storage_module
from profed.components.reaction_collections import guard, worker
from profed.topics.reactions_resolution_topic import claim_id, resolution_id


NOTE = "https://remote.example/notes/7"

REACTIONS = f"{NOTE}/emojiReactions"

NOW = datetime(2026, 9, 15, 12, 0, tzinfo=timezone.utc)

CONFIG = {"max_pages": 500,
          "min_wait": timedelta(hours=1),
          "max_wait": timedelta(days=30),
          "ramp": timedelta(days=90),
          "lease": 300.0,
          "sweep_interval": 3600.0}


def _like(n, **rest):
    return {"id": f"https://r.example/users/bob#react/{n}",
            "type": "Like",
            "actor": "https://r.example/users/bob",
            "object": NOTE,
            "content": "🎉",
            **rest}


class FakeStorage:
    def __init__(self, due=None, collection=None, claim=None):
        self.rows = due if due is not None else []
        self.collection = collection
        self.claim = claim
        self.asked = []

    async def due(self, now, lease):
        self.asked.append({"now": now, "lease": lease})
        return self.rows

    async def collection_of(self, object_url):
        return self.collection

    async def claim_of(self, object_url):
        return self.claim


@pytest.fixture
def store():
    backup = storage_module._instance

    def _use(due=None, collection=None, claim=None):
        storage_module._instance = FakeStorage(due, collection, claim)
        return storage_module._instance

    yield _use
    storage_module._instance = backup


class FakeWorkers:
    def __init__(self):
        self.submitted = []
        self.started = False

    def start(self, keys=()):
        self.started = True

    def submit(self, key, item=None):
        self.submitted.append((key, item))


@pytest.fixture
def pool():
    backup = worker._workers

    def _use():
        worker._workers = FakeWorkers()
        return worker._workers

    yield _use
    worker._workers = backup


def _reported(fake_bus):
    return [(message["event_type"], message["payload"])
            for message in fake_bus.topic("reactions_resolution").published]


@pytest.fixture(autouse=True)
def fresh():
    worker.configure(dict(CONFIG))
    worker._workers = None
    with patch.object(worker, "_now", lambda: NOW):
        yield
    worker._workers = None


def _documents(pages):
    async def _get(url):
        return ("succeeded", pages[url], None)

    return patch.object(worker, "_document", AsyncMock(side_effect=_get))


def _answer(state, retry_after=None):
    return patch.object(worker, "_document", AsyncMock(return_value=(state, {}, retry_after)))


async def _check(known=None, now=NOW, cycle=0, attempt=0, first_attempt_at=None):
    await worker.check(NOTE,
                       REACTIONS,
                       known,
                       now,
                       cycle,
                       attempt,
                       now if first_attempt_at is None else first_attempt_at)


def _claim(**rest):
    return {"object_url": NOTE,
            "cycle": 0,
            "attempt": 0,
            "state": "succeeded",
            "first_attempt_at": NOW,
            "attempted_at": NOW,
            "settled_at": NOW,
            "next_due_at": None,
            "stable_since": NOW,
            "content_hash": None,
            **rest}


def test_the_message_id_follows_the_reaction_url():
    assert worker.message_id_of("https://r/1") == worker.message_id_of("https://r/1")
    assert worker.message_id_of("https://r/1") != worker.message_id_of("https://r/2")


@pytest.mark.asyncio
async def test_the_reactions_of_a_collection_are_handed_on(fake_bus, store):
    store()
    pages = {REACTIONS: {"totalItems": 2, "orderedItems": [_like(1), _like(2)]}}

    with _documents(pages):
        await _check()

    published = fake_bus.topic("incoming_activities").published
    assert [message["object_id"] for message in published] == [_like(1)["id"], _like(2)["id"]]
    assert published[0]["payload"]["activity"]["content"] == "🎉"


@pytest.mark.asyncio
async def test_what_is_not_a_reaction_on_this_object_is_not_handed_on(fake_bus, store):
    store()
    foreign = _like(3, object="https://elsewhere.example/notes/1")
    pages = {REACTIONS: {"totalItems": 3, "orderedItems": [_like(1), foreign, _like(2, type="Announce")]}}

    with _documents(pages):
        await _check()

    assert [m["object_id"] for m in fake_bus.topic("incoming_activities").published] == [_like(1)["id"]]


@pytest.mark.asyncio
async def test_a_finished_read_is_reported_as_succeeded(fake_bus, store):
    store()

    with _documents({REACTIONS: {"totalItems": 0, "orderedItems": []}}):
        await _check()

    state, payload = _reported(fake_bus)[0]
    assert state == "succeeded"
    assert payload["attempt"] == 0
    assert payload["object_url"] == NOTE


@pytest.mark.asyncio
async def test_a_collection_that_is_not_there_is_reported_as_not_found(fake_bus, store):
    store()

    with _answer("not_found"):
        await _check(cycle=3)

    state, payload = _reported(fake_bus)[0]
    assert state == "not_found"
    assert (payload["cycle"], payload["attempt"]) == (3, 0)
    assert payload["next_due_at"] is not None


@pytest.mark.asyncio
async def test_a_collection_that_is_gone_is_reported_as_a_tombstone_without_a_next_turn(fake_bus, store):
    store()

    with _answer("tombstone"):
        await _check()

    state, payload = _reported(fake_bus)[0]
    assert state == "tombstone"
    assert payload["next_due_at"] is None


@pytest.mark.asyncio
async def test_a_refused_collection_is_reported_as_failed(fake_bus, store):
    store()

    with _answer("failed"):
        await _check(cycle=2, attempt=1)

    state, payload = _reported(fake_bus)[0]
    assert state == "failed"
    assert (payload["cycle"], payload["attempt"]) == (2, 1)


@pytest.mark.asyncio
async def test_a_page_that_disappears_in_the_middle_lets_the_round_try_again(fake_bus, store):
    store()
    second = f"{REACTIONS}?page=true&before=1"

    async def _get(url):
        return (("succeeded", {"totalItems": 9, "first": {"orderedItems": [_like(1)], "next": second}}, None)
                if url == REACTIONS else
                ("not_found", {}, None))

    with patch.object(worker, "_document", AsyncMock(side_effect=_get)):
        await _check()

    assert _reported(fake_bus)[0][0] == "failed"
    assert len(fake_bus.topic("incoming_activities").published) == 1


@pytest.mark.asyncio
async def test_a_failed_read_counts_up_and_waits(fake_bus, store):
    store()

    with patch.object(worker, "_document", AsyncMock(side_effect=RuntimeError("boom"))):
        await _check(cycle=1, attempt=2)

    state, payload = _reported(fake_bus)[0]
    assert state == "failed"
    assert payload["attempt"] == 2
    assert payload["cycle"] == 1


@pytest.mark.asyncio
async def test_a_server_that_asks_for_a_pause_gets_it(fake_bus, store):
    store()

    with _answer("failed", retry_after="3600"):
        await _check()

    assert _reported(fake_bus)[0][1]["next_due_at"] == (NOW + timedelta(hours=1)).isoformat()


@pytest.mark.asyncio
async def test_a_later_attempt_waits_longer(fake_bus, store):
    store()

    with patch.object(worker, "_document", AsyncMock(side_effect=RuntimeError("boom"))):
        await _check(attempt=0)
        await _check(attempt=4)

    first, later = [payload["next_due_at"] for _, payload in _reported(fake_bus)]
    assert later > first


@pytest.mark.asyncio
async def test_a_round_that_kept_failing_for_too_long_falls_back_to_the_refresh_rhythm(fake_bus, store):
    store()

    with patch.object(worker, "_document", AsyncMock(side_effect=RuntimeError("boom"))):
        await _check(attempt=9, first_attempt_at=NOW - timedelta(days=30))

    assert _reported(fake_bus)[0][1]["next_due_at"] == (NOW + timedelta(hours=1)).isoformat()


@pytest.mark.asyncio
async def test_reading_follows_the_next_page(fake_bus, store):
    store()
    second = f"{REACTIONS}?page=true&before=1"
    pages = {REACTIONS: {"totalItems": 2, "first": {"orderedItems": [_like(2)], "next": second}},
             second: {"orderedItems": [_like(1)]}}

    with _documents(pages):
        await _check()

    assert len(fake_bus.topic("incoming_activities").published) == 2


@pytest.mark.asyncio
async def test_reading_stops_when_the_announced_total_is_reached(fake_bus, store):
    store()
    never = "https://r.example/never"
    pages = {REACTIONS: {"totalItems": 1, "first": {"orderedItems": [_like(1)], "next": never}},
             never: {"orderedItems": [_like(2)]}}

    with _documents(pages) as asked:
        await _check()

    assert len(fake_bus.topic("incoming_activities").published) == 1
    assert never not in [call.args[0] for call in asked.await_args_list]


def test_what_was_read_is_summed_up_in_a_digest():
    assert worker.digest_of(["https://r/2", "https://r/1"]) == worker.digest_of(["https://r/1", "https://r/2"])
    assert worker.digest_of(["https://r/1"]) != worker.digest_of(["https://r/1", "https://r/2"])


@pytest.mark.asyncio
async def test_a_read_reports_what_it_saw(fake_bus, store):
    store()

    with _documents({REACTIONS: {"totalItems": 1, "orderedItems": [_like(1)]}}):
        await _check()

    assert _reported(fake_bus)[0][1]["content_hash"] == worker.digest_of([_like(1)["id"]])


@pytest.mark.asyncio
async def test_a_collection_that_did_not_change_keeps_the_moment_it_became_stable(fake_bus, store):
    store()
    known = _claim(stable_since=NOW - timedelta(days=10), content_hash=worker.digest_of([_like(1)["id"]]))

    with _documents({REACTIONS: {"totalItems": 1, "orderedItems": [_like(1)]}}):
        await _check(known=known)

    assert _reported(fake_bus)[0][1]["stable_since"] == (NOW - timedelta(days=10)).isoformat()


@pytest.mark.asyncio
async def test_a_collection_that_changed_becomes_stable_now(fake_bus, store):
    store()
    known = _claim(stable_since=NOW - timedelta(days=10), content_hash="something-else")

    with _documents({REACTIONS: {"totalItems": 1, "orderedItems": [_like(1)]}}):
        await _check(known=known)

    assert _reported(fake_bus)[0][1]["stable_since"] == NOW.isoformat()


@pytest.mark.asyncio
async def test_a_look_that_failed_keeps_what_was_seen_before(fake_bus, store):
    store()
    known = _claim(stable_since=NOW - timedelta(days=10), content_hash="cafe")

    with _answer("failed"):
        await _check(known=known)

    payload = _reported(fake_bus)[0][1]
    assert payload["stable_since"] == (NOW - timedelta(days=10)).isoformat()
    assert payload["content_hash"] == "cafe"


@pytest.mark.asyncio
async def test_a_collection_that_changed_is_looked_at_again_soon(fake_bus, store):
    store()

    with _documents({REACTIONS: {"totalItems": 0, "orderedItems": []}}):
        await _check()

    assert _reported(fake_bus)[0][1]["next_due_at"] == (NOW + timedelta(hours=1)).isoformat()


@pytest.mark.asyncio
async def test_what_has_been_quiet_for_longer_is_looked_at_less_often(fake_bus, store):
    store()
    digest = worker.digest_of([_like(1)["id"]])
    pages = {REACTIONS: {"totalItems": 1, "orderedItems": [_like(1)]}}

    with _documents(pages):
        await _check(known=_claim(stable_since=NOW - timedelta(days=1), content_hash=digest))
        await _check(known=_claim(stable_since=NOW - timedelta(days=45), content_hash=digest), cycle=1)

    recent, quiet = [payload["next_due_at"] for _, payload in _reported(fake_bus)]
    assert quiet > recent


@pytest.mark.asyncio
async def test_the_rhythm_never_grows_past_its_upper_bound(fake_bus, store):
    store()
    digest = worker.digest_of([_like(1)["id"]])

    with _documents({REACTIONS: {"totalItems": 1, "orderedItems": [_like(1)]}}):
        await _check(known=_claim(stable_since=NOW - timedelta(days=900), content_hash=digest))

    assert _reported(fake_bus)[0][1]["next_due_at"] == (NOW + timedelta(days=30)).isoformat()


def test_an_object_nobody_looked_at_yet_starts_at_the_beginning():
    assert worker.next_round(None, NOW) == (0, 0)


def test_a_settled_object_opens_a_new_round():
    for state in ("succeeded", "not_found", "tombstone"):
        assert worker.next_round(_claim(state=state, cycle=1), NOW) == (2, 0)


def test_an_object_that_is_not_due_yet_gets_no_round():
    assert worker.next_round(_claim(next_due_at=NOW + timedelta(minutes=1)), NOW) is None


def test_a_retry_stays_in_the_round_it_belongs_to():
    assert worker.next_round(_claim(state="failed", cycle=1, attempt=2), NOW) == (1, 3)


def test_a_round_that_kept_failing_for_too_long_opens_a_new_one():
    stale = _claim(state="failed", cycle=1, attempt=2, first_attempt_at=NOW - timedelta(days=30))

    assert worker.next_round(stale, NOW) == (2, 0)


def test_a_claim_somebody_else_is_working_on_is_left_alone():
    assert worker.next_round(_claim(state="attempting", attempted_at=NOW), NOW) is None


def test_a_claim_nobody_finished_is_taken_over_with_the_next_attempt():
    abandoned = _claim(state="attempting", cycle=1, attempt=2, attempted_at=NOW - timedelta(hours=1))

    assert worker.next_round(abandoned, NOW) == (1, 3)


def test_the_claim_is_the_same_for_every_instance():
    assert claim_id(NOTE, 1, 2) == claim_id(NOTE, 1, 2)


def test_a_later_attempt_is_a_new_claim():
    assert claim_id(NOTE, 1, 2) != claim_id(NOTE, 1, 3)


def test_a_later_round_is_a_new_claim():
    assert claim_id(NOTE, 1, 2) != claim_id(NOTE, 2, 2)


def test_another_object_is_another_claim():
    assert claim_id(NOTE, 1, 2) != claim_id("https://r/8", 1, 2)


def test_a_result_is_its_own_message():
    assert resolution_id(NOTE, 1, 2, "succeeded") != claim_id(NOTE, 1, 2)
    assert resolution_id(NOTE, 1, 2, "succeeded") != resolution_id(NOTE, 1, 2, "failed")


@pytest.mark.asyncio
async def test_the_worker_claims_the_object_before_it_reads_it(fake_bus, store):
    store(collection={"object_url": NOTE, "collection_url": REACTIONS}, claim=None)

    with _documents({REACTIONS: {"totalItems": 0, "orderedItems": []}}):
        await worker.step(NOTE, asyncio.Queue())

    assert [state for state, _ in _reported(fake_bus)] == ["attempting", "succeeded"]


@pytest.mark.asyncio
async def test_an_object_claimed_by_somebody_else_is_not_read(fake_bus, store):
    store(collection={"object_url": NOTE, "collection_url": REACTIONS}, claim=None)

    with _documents({REACTIONS: {"totalItems": 0, "orderedItems": []}}) as asked:
        await worker.step(NOTE, asyncio.Queue())
        await worker.step(NOTE, asyncio.Queue())

    assert len(asked.await_args_list) == 1


@pytest.mark.asyncio
async def test_an_object_whose_collection_is_gone_is_not_read(fake_bus, store):
    store(collection=None, claim=None)

    with _documents({}) as asked:
        await worker.step(NOTE, asyncio.Queue())

    assert asked.await_args_list == []
    assert _reported(fake_bus) == []


@pytest.mark.asyncio
async def test_an_object_that_is_not_due_yet_is_not_read(fake_bus, store):
    store(collection={"object_url": NOTE, "collection_url": REACTIONS},
          claim=_claim(next_due_at=NOW + timedelta(days=1)))

    with _documents({}) as asked:
        await worker.step(NOTE, asyncio.Queue())

    assert asked.await_args_list == []
    assert _reported(fake_bus) == []


@pytest.mark.asyncio
async def test_the_worker_empties_the_queue_it_was_handed(fake_bus, store):
    store(collection=None, claim=None)
    queue = asyncio.Queue()
    queue.put_nowait(NOTE)
    queue.put_nowait(NOTE)

    await worker.step(NOTE, queue)

    assert queue.empty()


@pytest.mark.asyncio
async def test_a_due_object_is_handed_to_the_workers(fake_bus, store, pool):
    store([{"object_url": NOTE}])
    workers = pool()

    assert await guard.sweep(CONFIG) == 1
    assert workers.submitted == [(NOTE, NOTE)]


@pytest.mark.asyncio
async def test_the_sweep_claims_nothing_itself(fake_bus, store, pool):
    store([{"object_url": NOTE}])
    pool()

    await guard.sweep(CONFIG)

    assert _reported(fake_bus) == []


@pytest.mark.asyncio
async def test_an_object_that_is_not_due_is_not_handed_on(fake_bus, store, pool):
    store([])
    workers = pool()

    assert await guard.sweep(CONFIG) == 0
    assert workers.submitted == []


@pytest.mark.asyncio
async def test_the_sweep_asks_the_storage_what_is_due_now(fake_bus, store, pool):
    fake = store()
    pool()

    await guard.sweep(CONFIG)

    assert fake.asked[0]["lease"] == timedelta(seconds=300)
    assert fake.asked[0]["now"].tzinfo is not None


@pytest.mark.asyncio
async def test_the_watch_sweeps_and_waits(fake_bus, store, pool):
    fake = store()
    pool()
    waited = []

    async def _sleep(seconds):
        waited.append(seconds)
        raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        await guard.watch(CONFIG, sleep=_sleep)

    assert waited == [3600.0]
    assert fake.asked[0]["lease"] == timedelta(seconds=300)


@pytest.mark.asyncio
async def test_the_claim_waits_its_own_moment_before_it_is_written(fake_bus, store):
    store()
    seen = []

    async def _spread():
        seen.append(len(fake_bus.topic("reactions_resolution").published))

    with patch.object(worker, "claim_spread", _spread):
        assert await worker.claimed(NOTE, REACTIONS, 0, 0)

    assert seen == [0]


@pytest.mark.parametrize("body, state, document", [({"totalItems": 1}, "succeeded", {"totalItems": 1}),
                                                   (["x"], "succeeded", {}),
                                                   ("x", "succeeded", {})])
async def test_a_collection_is_an_object(body, state, document):
    response = Mock(is_success=True, json=Mock(return_value=body))

    with patch.object(worker, "HttpClient", Mock(return_value=Mock(get=AsyncMock(return_value=response)))):
        assert await worker._document(REACTIONS) == (state, document, None)


async def test_a_collection_nobody_can_read_is_a_failure():
    response = Mock(is_success=True, json=Mock(side_effect=ValueError()))

    with patch.object(worker, "HttpClient", Mock(return_value=Mock(get=AsyncMock(return_value=response)))):
        assert await worker._document(REACTIONS) == ("failed", {}, None)


async def test_a_reaction_is_handed_on_in_its_canonical_form(fake_bus):
    await worker._hand_on({"id": "https://a.test/likes/1",
                           "type": "Like",
                           "actor": "https://a.test/users/1",
                           "object": "https://a.test/notes/1",
                           "content": 17})

    [event] = fake_bus.topic("incoming_activities").published
    assert (event["event_type"], event["object_id"]) == ("Like", "https://a.test/likes/1")
    assert event["payload"] == {"username": "",
                                "activity": {"actor": "https://a.test/users/1", "object": "https://a.test/notes/1"}}

