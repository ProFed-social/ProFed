# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import re
import pytest
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock
from profed.federation.claims import ClaimStorage, make_claims
from profed.topics import known_server_resolution
from profed.topics.common import resolution_states
from _fakes import FakeClaimStorage


def noon() -> datetime:
    return datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc)


def a_host() -> str:
    return "pleroma.test"


@pytest.fixture
def conn():
    return MagicMock(execute=AsyncMock(), fetch=AsyncMock(return_value=[]), fetchrow=AsyncMock(return_value=None))


def shelf(conn, **more) -> ClaimStorage:
    return ClaimStorage(MagicMock(acquire=MagicMock(return_value=MagicMock(__aenter__=AsyncMock(return_value=conn),
                                                                           __aexit__=AsyncMock(return_value=False)))),
                        schema="shelf",
                        table="book",
                        column="isbn",
                        **more)


@pytest.fixture
def store(conn):
    return shelf(conn)


def said(call) -> tuple:
    return re.sub(r"\s+", " ", call.await_args.args[0]).strip(), call.await_args.args[1:]


async def test_there_is_one_claim_per_subject(store, conn):
    await store.ensure_claims()

    statements = [re.sub(r"\s+", " ", call.args[0]) for call in conn.execute.await_args_list]
    assert any("CREATE UNLOGGED TABLE IF NOT EXISTS shelf.claim" in s and "PRIMARY KEY (object_id)" in s
               for s in statements)
    assert any("claim_due ON shelf.claim (next_due_at)" in s for s in statements)


async def test_a_claim_replaces_the_one_before_it(store, conn):
    await store.record_resolution(a_host(), 1, 2, "attempting", noon(), None)

    sql, values = said(conn.execute)
    assert re.search(r"INSERT INTO shelf\.claim .*ON CONFLICT \(object_id\) DO UPDATE", sql)
    assert values == (a_host(), 1, 2, "attempting", noon(), None)


async def test_the_times_of_a_claim_carry_their_type(store, conn):
    await store.record_resolution(a_host(), 1, 2, "failed", noon(), noon())

    sql, _ = said(conn.execute)
    assert sql.count("CASE WHEN $4 = 'attempting' THEN $5::timestamptz END") == 2
    assert sql.count("CASE WHEN $4 <> 'attempting' THEN $5::timestamptz END") == 1
    assert "$6::timestamptz" in sql


async def test_a_round_keeps_the_moment_its_first_attempt_started(store, conn):
    await store.record_resolution(a_host(), 1, 1, "attempting", noon(), None)

    assert ("first_attempt_at = COALESCE(CASE WHEN claim.cycle = EXCLUDED.cycle THEN claim.first_attempt_at END, "
            "EXCLUDED.first_attempt_at)") in said(conn.execute)[0]


@pytest.mark.parametrize("column", ["attempted_at", "settled_at"])
async def test_the_times_of_a_claim_belong_to_their_cycle(store, conn, column):
    await store.record_resolution(a_host(), 1, 1, "attempting", noon(), None)

    assert (f"{column} = COALESCE(EXCLUDED.{column}, "
            f"CASE WHEN claim.cycle = EXCLUDED.cycle THEN claim.{column} END)") in said(conn.execute)[0]


async def test_every_event_decides_anew_when_the_next_turn_is(store, conn):
    await store.record_resolution(a_host(), 1, 1, "tombstone", noon(), None)

    assert said(conn.execute)[0].endswith("next_due_at = EXCLUDED.next_due_at")


async def test_a_subject_is_read_together_with_its_claim(store, conn):
    conn.fetchrow.return_value = {"isbn": "3", "title": "T", "cycle": None}

    assert await store.subject_of("3") == {"isbn": "3", "title": "T", "cycle": None}

    sql, values = said(conn.fetchrow)
    assert "FROM shelf.book AS s LEFT JOIN shelf.claim AS c ON c.object_id = s.isbn WHERE s.isbn = $1" in sql
    assert all(f"c.{column}" in sql for column in ("cycle", "attempt", "state", "first_attempt_at", "attempted_at",
                                                   "settled_at", "next_due_at"))
    assert values == ("3",)


async def test_what_is_no_subject_any_more_has_no_claim_either(store):
    assert await store.subject_of("3") is None


async def test_only_what_is_still_a_subject_is_due_and_only_once(store, conn):
    conn.fetch.return_value = [{"object_id": "3"}, {"object_id": "4"}]

    assert await store.due(noon(), timedelta(minutes=5)) == ["3", "4"]

    sql, values = said(conn.fetch)
    assert sql.startswith("SELECT DISTINCT s.isbn AS object_id "
                          "FROM shelf.book AS s LEFT JOIN shelf.claim AS c ON c.object_id = s.isbn "
                          "WHERE")
    assert values == (noon(), timedelta(minutes=5))


async def test_a_look_somebody_is_busy_with_is_due_again_only_after_the_lease(store, conn):
    await store.due(noon(), timedelta(minutes=5))

    assert "(c.state = 'attempting' AND c.attempted_at <= $1::timestamptz - $2::interval)" in said(conn.fetch)[0]


async def test_a_settled_round_is_due_when_its_turn_has_come(store, conn):
    await store.due(noon(), timedelta(minutes=5))

    assert "(c.state IS DISTINCT FROM 'attempting' AND c.next_due_at <= $1::timestamptz)" in said(conn.fetch)[0]


async def test_what_has_no_next_turn_is_due_unless_it_is_final(store, conn):
    await store.due(noon(), timedelta(minutes=5))

    assert ("(c.state IS DISTINCT FROM 'attempting' AND "
            "c.state IS DISTINCT FROM 'tombstone' AND "
            "c.next_due_at IS NULL)") in said(conn.fetch)[0]


async def test_a_component_can_say_itself_what_a_deadline_is(conn):
    store = shelf(conn, deadline="LEAST(c.next_due_at, s.lent_until)")

    await store.due(noon(), timedelta(minutes=5))
    await store.subject_of("3")

    assert said(conn.fetch)[0].count("LEAST(c.next_due_at, s.lent_until)") == 2
    assert "LEAST(c.next_due_at, s.lent_until) AS next_due_at" in said(conn.fetchrow)[0]


@pytest.fixture
def known():
    return FakeClaimStorage()


def projected(known, *rest) -> tuple:
    async def storage():
        return known

    return make_claims(known_server_resolution, storage, *rest)


def logged(state, cycle, attempt, at, host=a_host(), **rest) -> tuple:
    return (state, host, at, {"cycle": cycle, "attempt": attempt, **rest})


async def replayed(fake_bus, known, *events, learned=()) -> None:
    fake_bus.topic("known_server_resolution").messages = [(number, *event) for number, event in enumerate(events, 1)]

    _, rebuild = projected(known, *learned)
    await rebuild()


async def test_a_claim_is_remembered_with_the_time_it_was_logged(fake_bus, known):
    await replayed(fake_bus, known, logged("attempting", 1, 2, noon() - timedelta(days=40)))

    assert known.claims[a_host()] == {"cycle": 1,
                                      "attempt": 2,
                                      "state": "attempting",
                                      "first_attempt_at": noon() - timedelta(days=40),
                                      "attempted_at": noon() - timedelta(days=40),
                                      "settled_at": None,
                                      "next_due_at": None}


@pytest.mark.parametrize("state", sorted(resolution_states()))
async def test_every_result_of_an_attempt_is_written_down(fake_bus, known, state):
    await replayed(fake_bus, known, logged(state, 0, 0, noon()))

    assert known.claims[a_host()]["state"] == state


def test_the_projection_covers_every_verb_of_a_resolution_topic(known):
    assert projected(known)[0].verbs == resolution_states()


async def test_a_result_brings_the_next_turn_along(fake_bus, known):
    due = noon() + timedelta(days=2)

    await replayed(fake_bus,
                   known,
                   logged("attempting", 0, 0, noon()),
                   logged("succeeded", 0, 0, noon(), next_due_at=due.isoformat()))

    assert known.claims[a_host()]["next_due_at"] == due


async def test_a_final_result_forgets_the_turn_the_failure_before_asked_for(fake_bus, known):
    await replayed(fake_bus,
                   known,
                   logged("failed", 0, 0, noon(), next_due_at=(noon() + timedelta(minutes=5)).isoformat()),
                   logged("tombstone", 0, 1, noon() + timedelta(hours=1)))

    assert known.claims[a_host()]["next_due_at"] is None


async def test_every_subject_keeps_its_own_claim(fake_bus, known):
    await replayed(fake_bus,
                   known,
                   logged("attempting", 0, 0, noon()),
                   logged("attempting", 2, 0, noon(), host="mastodon.test"))

    assert (known.claims[a_host()]["cycle"], known.claims["mastodon.test"]["cycle"]) == (0, 2)


async def test_a_malformed_claim_never_reaches_the_table(fake_bus, known):
    await replayed(fake_bus, known, logged("claimed", 0, 0, noon()), logged("attempting", 0, -1, noon()))

    assert known.claims == {}


async def test_what_a_component_learned_is_handed_to_it_with_every_event(fake_bus, known):
    learned = AsyncMock()

    await replayed(fake_bus,
                   known,
                   logged("attempting", 0, 0, noon()),
                   logged("succeeded", 0, 0, noon(), content_hash="cafe"),
                   learned=(learned,))

    assert [call.args[0] for call in learned.await_args_list] == [a_host(), a_host()]
    assert [call.args[1].get("content_hash") for call in learned.await_args_list] == [None, "cafe"]


async def test_what_a_component_learned_is_known_before_the_claim_ends(fake_bus, known):
    async def learned(object_id, payload):
        seen.append(known.claims.get(object_id, {}).get("state"))

    seen: list = []
    await replayed(fake_bus,
                   known,
                   logged("attempting", 0, 0, noon()),
                   logged("succeeded", 0, 0, noon()),
                   learned=(learned,))

    assert seen == [None, "attempting"]

