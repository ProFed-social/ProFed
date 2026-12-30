# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio
import pytest
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch
from profed.federation import rounds
from profed.federation.rounds import Outcome, given_up, make_rounds, next_round, watch
from _fakes import FakeClaimStorage


def noon() -> datetime:
    return datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc)


def settings() -> dict:
    return {"lease": 300.0, "sweep_interval": 3600.0}


def the_book() -> str:
    return "3"


def a_book(state=None, cycle=0, attempt=0, attempted_at=noon(), next_due_at=None, first_attempt_at=noon()) -> dict:
    return {"isbn": the_book(),
            "cycle": None if state is None else cycle,
            "attempt": None if state is None else attempt,
            "state": state,
            "first_attempt_at": None if state is None else first_attempt_at,
            "attempted_at": None if state is None else attempted_at,
            "settled_at": None if state in (None, "attempting") else attempted_at,
            "next_due_at": next_due_at}


def a_turn(book) -> dict:
    turn = next_round(book, noon(), settings())
    assert turn is not None

    return turn


def numbered(book) -> tuple:
    return (a_turn(book)["cycle"], a_turn(book)["attempt"])


def started_at(book) -> datetime:
    return a_turn(book)["first_attempt_at"]


def test_a_subject_nobody_claimed_starts_the_first_round():
    assert a_turn(a_book()) == {**a_book(), "cycle": 0, "attempt": 0, "first_attempt_at": noon()}


def test_a_subject_nobody_claimed_waits_until_it_is_due():
    assert next_round(a_book(next_due_at=noon() + timedelta(seconds=1)), noon(), settings()) is None


def test_a_claim_somebody_still_holds_blocks():
    held = a_book("attempting", attempted_at=noon() - timedelta(minutes=1))

    assert next_round(held, noon(), settings()) is None


def test_a_claim_nobody_finished_is_taken_over_at_the_next_attempt():
    assert numbered(a_book("attempting", cycle=1, attempted_at=noon() - timedelta(hours=1))) == (1, 1)


def test_a_settled_round_that_waits_for_its_turn_blocks():
    waiting = a_book("succeeded", cycle=1, next_due_at=noon() + timedelta(seconds=1))

    assert next_round(waiting, noon(), settings()) is None


def test_a_settled_round_whose_turn_has_come_opens_the_next():
    assert numbered(a_book("succeeded", cycle=1, attempt=3, next_due_at=noon())) == (2, 0)


def test_a_round_without_a_turn_is_due_at_once():
    assert numbered(a_book("succeeded", cycle=1)) == (2, 0)


def test_a_failure_is_retried_in_the_round_it_belongs_to():
    assert numbered(a_book("failed", cycle=1, attempt=2, next_due_at=noon())) == (1, 3)


def test_a_round_that_ran_out_of_time_starts_over():
    spent = a_book("failed", cycle=1, attempt=9, next_due_at=noon(), first_attempt_at=noon() - timedelta(days=3))

    assert numbered(spent) == (2, 0)


def test_a_retry_keeps_the_time_its_round_started():
    started = noon() - timedelta(hours=2)

    assert started_at(a_book("failed", cycle=1, first_attempt_at=started)) == started


def test_a_retry_whose_start_nobody_knows_counts_from_now():
    assert started_at(a_book("failed", first_attempt_at=None)) == noon()


def test_a_new_round_starts_its_own_clock():
    assert started_at(a_book("succeeded", cycle=1, first_attempt_at=noon() - timedelta(hours=2))) == noon()


@pytest.mark.parametrize("attempt, started, finished", [(0, timedelta(0), False),
                                                        (9, timedelta(hours=20), False),
                                                        (8, timedelta(hours=40), True),
                                                        (0, timedelta(days=3), True)])
def test_a_round_is_given_up_when_the_next_retry_would_come_too_late(attempt, started, finished):
    turn = a_book("attempting", attempt=attempt, first_attempt_at=noon() - started)

    assert given_up(turn, noon(), settings()) is finished


class Shelf(FakeClaimStorage):
    def __init__(self, *books):
        super().__init__()
        self.books = books

    def subjects(self):
        return {isbn: {"isbn": isbn} for isbn in self.books}


class Reader:
    def __init__(self, outcome=Outcome("succeeded"), books=(the_book(),), config=None):
        self.shelf = Shelf(*books)
        self.published = []
        self.seen = []
        self.ids = set()
        self.look = AsyncMock(return_value=outcome)
        self.step, self.workers, self.submit_due = make_rounds("reading",
                                                               settings() if config is None else config,
                                                               self.storage,
                                                               self.publish,
                                                               self.look)

    async def storage(self):
        return self.shelf

    async def publish(self, state, object_id, payload):
        taken = (object_id, payload["cycle"], payload["attempt"], state)
        if taken in self.ids:
            return False

        self.ids.add(taken)
        self.published.append((state, payload))
        return True

    def reported(self) -> list:
        return [(state, payload["cycle"], payload["attempt"]) for state, payload in self.published]

    def turns(self) -> list:
        return [payload["next_due_at"] for state, payload in self.published if state != "attempting"]

    async def stepped(self, now=noon(), queue=None):
        with patch.object(rounds, "datetime", **{"now.return_value": now}):
            return await self.step(the_book(), asyncio.Queue() if queue is None else queue)

    async def caught_up(self, now):
        for state, payload in self.published[len(self.seen):]:
            await self.shelf.record_resolution(the_book(),
                                               payload["cycle"],
                                               payload["attempt"],
                                               state,
                                               now,
                                               (datetime.fromisoformat(payload["next_due_at"])
                                                if payload["next_due_at"] is not None else
                                                None))

        self.seen = list(self.published)

    async def claimed(self, state, cycle=0, attempt=0, logged_at=noon(), next_due_at=None):
        await self.shelf.record_resolution(the_book(), cycle, attempt, "attempting", logged_at, None)

        if state != "attempting":
            await self.shelf.record_resolution(the_book(), cycle, attempt, state, logged_at, next_due_at)


async def test_a_subject_is_claimed_before_somebody_looks_at_it_and_reported_afterwards():
    reader = Reader()
    seen = []

    async def look(book, now):
        seen.extend(reader.reported())
        return Outcome("succeeded")

    reader.look.side_effect = look

    await reader.stepped()

    assert seen == [("attempting", 0, 0)]
    assert reader.reported() == [("attempting", 0, 0), ("succeeded", 0, 0)]


async def test_the_look_gets_the_subject_with_its_round():
    reader = Reader()
    await reader.claimed("failed", cycle=2, attempt=1, logged_at=noon() - timedelta(hours=1))

    await reader.stepped()

    [book, now] = reader.look.await_args.args
    assert (book["isbn"], book["cycle"], book["attempt"]) == (the_book(), 2, 2)
    assert (book["first_attempt_at"], now) == (noon() - timedelta(hours=1), noon())


async def test_what_is_no_subject_any_more_is_neither_claimed_nor_looked_at():
    reader = Reader(books=())

    await reader.stepped()

    assert (reader.published, reader.look.await_count) == ([], 0)


async def test_a_subject_that_is_not_due_is_left_alone():
    reader = Reader()
    await reader.claimed("succeeded", next_due_at=noon() + timedelta(days=1))

    await reader.stepped()

    assert (reader.published, reader.look.await_count) == ([], 0)


async def test_a_subject_another_instance_holds_is_left_alone():
    reader = Reader()
    await reader.claimed("attempting", logged_at=noon() - timedelta(minutes=1))

    await reader.stepped()

    assert (reader.published, reader.look.await_count) == ([], 0)


async def test_losing_the_race_for_the_claim_stops_the_look():
    reader = Reader()

    await reader.stepped()
    await reader.stepped()

    assert reader.look.await_count == 1


async def test_a_due_subject_is_claimed_for_the_next_cycle():
    reader = Reader()
    await reader.claimed("succeeded", cycle=3, next_due_at=noon() - timedelta(days=1))

    await reader.stepped()

    assert reader.reported() == [("attempting", 4, 0), ("succeeded", 4, 0)]


async def test_an_abandoned_claim_is_taken_over():
    reader = Reader()
    await reader.claimed("attempting", logged_at=noon() - timedelta(hours=1))

    await reader.stepped()

    assert reader.reported() == [("attempting", 0, 1), ("succeeded", 0, 1)]


async def test_a_step_empties_its_queue_and_never_asks_to_come_back():
    queue: asyncio.Queue = asyncio.Queue()
    queue.put_nowait(the_book())
    queue.put_nowait(the_book())

    assert await Reader().stepped(queue=queue) is None
    assert queue.empty()


async def test_a_look_that_crashes_leaves_the_claim_open():
    reader = Reader()
    reader.look.side_effect = RuntimeError("nope")

    with pytest.raises(RuntimeError):
        await reader.stepped()

    assert reader.reported() == [("attempting", 0, 0)]


@pytest.mark.parametrize("state, reported", [("read", "succeeded"),
                                             ("unchanged", "succeeded"),
                                             ("failed", "failed"),
                                             ("not_found", "not_found"),
                                             ("tombstone", "tombstone")])
async def test_a_look_is_reported_in_the_words_of_the_resolution_topics(state, reported):
    reader = Reader(Outcome(state))

    await reader.stepped()

    assert reader.reported()[-1][0] == reported


async def test_a_look_says_itself_when_the_next_one_is_due():
    reader = Reader(Outcome("read", noon() + timedelta(days=4)))

    await reader.stepped()

    assert reader.turns() == [(noon() + timedelta(days=4)).isoformat()]


async def test_a_look_that_needs_no_other_one_has_no_next_turn():
    reader = Reader(Outcome("tombstone", None))

    await reader.stepped()

    assert reader.turns() == [None]


async def test_a_claim_has_no_next_turn():
    reader = Reader()

    await reader.stepped()

    assert reader.published[0] == ("attempting", {"cycle": 0, "attempt": 0, "next_due_at": None})


async def test_a_failure_is_retried_after_the_shared_initial_wait():
    reader = Reader(Outcome("failed", noon() + timedelta(days=4)))

    await reader.stepped()

    assert reader.turns() == [(noon() + timedelta(minutes=5)).isoformat()]


async def test_a_later_attempt_waits_longer():
    reader = Reader(Outcome("failed"))
    await reader.claimed("failed", attempt=3, logged_at=noon() - timedelta(hours=1))

    await reader.stepped()

    assert reader.turns() == [(noon() + timedelta(minutes=80)).isoformat()]


@pytest.mark.parametrize("asked, wait", [("3600", timedelta(hours=1)),
                                         ("5", timedelta(minutes=5)),
                                         ("9999999", timedelta(days=1))])
async def test_a_server_that_asks_for_a_pause_gets_it_within_limits(asked, wait):
    reader = Reader(Outcome("failed", retry_after=asked))

    await reader.stepped()

    assert reader.turns() == [(noon() + wait).isoformat()]


async def test_a_failure_waits_at_most_the_configured_maximum():
    reader = Reader(Outcome("failed"), config={**settings(), "max_retry": "60"})

    await reader.stepped()

    assert reader.turns() == [(noon() + timedelta(minutes=1)).isoformat()]


async def test_a_round_that_ran_out_of_time_waits_as_the_look_says():
    reader = Reader(Outcome("failed", noon() + timedelta(days=4)))
    await reader.claimed("attempting", attempt=9, logged_at=noon() - timedelta(days=3))

    await reader.stepped()

    assert reader.reported()[-1] == ("failed", 0, 10)
    assert reader.turns() == [(noon() + timedelta(days=4)).isoformat()]


async def test_a_failure_that_has_no_time_for_another_retry_waits_as_the_look_says():
    reader = Reader(Outcome("failed", noon() + timedelta(days=4)))
    await reader.claimed("failed", attempt=8, logged_at=noon() - timedelta(hours=43))

    await reader.stepped()

    assert reader.reported()[-1] == ("failed", 0, 9)
    assert reader.turns() == [(noon() + timedelta(days=4)).isoformat()]


async def test_who_never_answers_is_left_alone_after_two_days():
    reader = Reader(Outcome("failed", noon() + timedelta(days=30)))

    for now in (noon() + timedelta(hours=hour) for hour in range(24 * 20)):
        await reader.stepped(now)
        await reader.caught_up(now)

    assert reader.look.await_count == 10
    assert reader.turns()[-1] == (noon() + timedelta(days=30)).isoformat()


async def test_what_a_look_learned_travels_with_its_result():
    reader = Reader(Outcome("read", learned={"content_hash": "cafe"}))

    await reader.stepped()

    assert reader.published[-1] == ("succeeded",
                                    {"content_hash": "cafe", "cycle": 0, "attempt": 0, "next_due_at": None})
    assert "content_hash" not in reader.published[0][1]


async def test_a_claim_waits_its_own_moment_before_it_is_written_and_a_result_does_not():
    reader = Reader()
    seen = []

    async def spread():
        seen.append(len(reader.published))

    with patch.object(rounds, "claim_spread", spread):
        await reader.stepped()

    assert seen == [0]


async def test_everything_that_is_due_is_submitted():
    reader = Reader(books=("1", "2", "3"))
    await reader.claimed("attempting", logged_at=datetime.now(timezone.utc) - timedelta(seconds=10))

    with patch.object(reader.workers, "submit") as submit:
        assert await reader.submit_due() == 2

    assert [call.args for call in submit.call_args_list] == [("1", "1"), ("2", "2")]


async def test_a_submitted_subject_is_looked_at_by_the_workers():
    reader = Reader()
    reader.workers.start()

    await reader.submit_due()
    await asyncio.sleep(0.5)
    await reader.workers.stop()

    assert reader.reported() == [("attempting", 0, 0), ("succeeded", 0, 0)]


async def test_the_watcher_keeps_sweeping_after_a_failure():
    waited = []
    sweep = AsyncMock(side_effect=[RuntimeError("nope"), 3])

    async def sleep(seconds):
        waited.append(seconds)
        if len(waited) == 2:
            raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        await watch("reading", sweep, settings(), sleep=sleep)

    assert (waited, sweep.await_count) == ([3600.0, 3600.0], 2)

