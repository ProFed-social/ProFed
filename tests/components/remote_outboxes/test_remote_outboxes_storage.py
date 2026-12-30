# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import re
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock

import pytest

from profed.components.remote_outboxes import storage as storage_module
from profed.components.remote_outboxes.storage import RemoteOutboxesStorage


def noon() -> datetime:
    return datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)


def mia() -> str:
    return "https://masto.example/users/mia"


@pytest.fixture
def conn():
    return MagicMock(execute=AsyncMock(), fetch=AsyncMock(return_value=[]), fetchrow=AsyncMock(return_value=None))


@pytest.fixture
def store(conn):
    return RemoteOutboxesStorage(
        MagicMock(acquire=MagicMock(return_value=MagicMock(__aenter__=AsyncMock(return_value=conn),
                                                           __aexit__=AsyncMock(return_value=False)))))


def said(call) -> tuple:
    return re.sub(r"\s+", " ", call.await_args.args[0]).strip(), call.await_args.args[1:]


def statements(conn) -> list[str]:
    return [re.sub(r"\s+", " ", call.args[0]) for call in conn.execute.await_args_list]


@pytest.mark.parametrize("table, key", [("follow", "username, actor_url"),
                                        ("outbox", "actor_url"),
                                        ("arrival", "actor_url"),
                                        ("silence", "actor_url, since"),
                                        ("received", "username, object_key"),
                                        ("look", "actor_url"),
                                        ("profile", "username"),
                                        ("claim", "object_id")])
async def test_everything_has_its_table(store, conn, table, key):
    await store.ensure_schema(timedelta(days=1))

    assert any(f"remote_outboxes.{table} (" in statement and f"PRIMARY KEY ({key})" in statement
               for statement in statements(conn))


async def test_the_deadlines_come_after_the_tables_they_read(store, conn):
    await store.ensure_schema(timedelta(days=1))

    assert "CREATE OR REPLACE VIEW remote_outboxes.actor" in statements(conn)[-1]


async def test_silence_is_due_after_the_configured_wait(store, conn):
    await store.ensure_schema(timedelta(hours=2))

    assert ("CASE WHEN quiet.since < l.looked_at THEN l.next_due_at "
            "ELSE quiet.since + make_interval(secs => 7200.0) END AS due_at") in statements(conn)[-1]


async def test_a_deadline_that_passed_in_silence_stays_although_somebody_spoke_again(store, conn):
    await store.ensure_schema(timedelta(days=1))

    assert "WHERE d.until IS NULL OR d.until > d.due_at ORDER BY d.due_at LIMIT 1" in statements(conn)[-1]


async def test_only_what_happened_after_the_last_look_and_the_follow_counts(store, conn):
    await store.ensure_schema(timedelta(days=1))

    assert "s.until > GREATEST(f.followed_at, l.looked_at)" in statements(conn)[-1]
    assert "a.first_heard_at > GREATEST(f.followed_at, l.looked_at)" in statements(conn)[-1]


async def test_a_failed_or_final_look_says_itself_when_the_next_one_is(store, conn):
    await store.due(noon(), timedelta(minutes=15))

    assert ("CASE WHEN c.state IN ('attempting', 'failed', 'tombstone') THEN c.next_due_at ELSE s.due_at END "
            "<= $1::timestamptz") in said(conn.fetch)[0]
    assert "remote_outboxes.actor AS s LEFT JOIN remote_outboxes.claim AS c" in said(conn.fetch)[0]


async def test_a_follow_keeps_the_time_it_began(store, conn):
    await store.follow("alice", mia(), noon())

    sql, values = said(conn.execute)
    assert "remote_outboxes.follow (username, actor_url, followed_at)" in sql
    assert sql.endswith("ON CONFLICT DO NOTHING")
    assert values == ("alice", mia(), noon())


async def test_a_follow_ends_for_the_one_who_ended_it(store, conn):
    await store.unfollow("alice", mia())

    sql, values = said(conn.execute)
    assert sql == "DELETE FROM remote_outboxes.follow WHERE username = $1 AND actor_url = $2"
    assert values == ("alice", mia())


async def test_an_outbox_can_move(store, conn):
    await store.remember_outbox(mia(), f"{mia()}/outbox")

    sql, values = said(conn.execute)
    assert "ON CONFLICT (actor_url) DO UPDATE SET outbox_url = EXCLUDED.outbox_url" in sql
    assert values == (mia(), f"{mia()}/outbox")


async def test_an_arrival_is_one_statement(store, conn):
    await store.record_arrival(mia(), "alice", "https://n/1", noon(), timedelta(days=1), noon() - timedelta(days=31))

    sql, values = said(conn.execute)
    assert sql == "SELECT remote_outboxes.record_arrival($1, $2, $3, $4, $5, $6)"
    assert values == (mia(), "alice", "https://n/1", noon(), timedelta(days=1), noon() - timedelta(days=31))


async def test_an_arrival_ends_a_silence_that_was_long_enough(store, conn):
    await store.ensure_schema(timedelta(days=1))

    body = next(statement for statement in statements(conn) if "FUNCTION remote_outboxes.record_arrival" in statement)
    assert "a.heard_at + p_min_wait < p_arrived_at" in body
    assert "heard_at = GREATEST(arrival.heard_at, EXCLUDED.heard_at)" in body
    assert "p_object_key IS NOT NULL AND p_arrived_at >= p_kept_from" in body


async def test_what_is_too_old_to_be_looked_for_is_forgotten(store, conn):
    await store.forget_received(noon())

    assert said(conn.execute) == ("DELETE FROM remote_outboxes.received WHERE arrived_at < $1", (noon(),))


async def test_the_last_look_is_the_one_that_counts(store, conn):
    await store.record_look(mia(), noon(), noon() + timedelta(days=1))

    sql, values = said(conn.execute)
    assert sql.endswith("SET looked_at = EXCLUDED.looked_at, next_due_at = EXCLUDED.next_due_at")
    assert values == (mia(), noon(), noon() + timedelta(days=1))


async def test_a_profile_is_kept_as_it_was_last_described(store, conn):
    await store.remember_profile("alice", {"id": "https://example.com/actors/alice"})

    sql, values = said(conn.execute)
    assert "ON CONFLICT (username) DO UPDATE SET document = EXCLUDED.document" in sql
    assert values == ("alice", {"id": "https://example.com/actors/alice"})


async def test_a_profile_can_be_forgotten(store, conn):
    await store.forget_profile("alice")

    assert said(conn.execute) == ("DELETE FROM remote_outboxes.profile WHERE username = $1", ("alice",))


async def test_the_followers_of_somebody_are_read_with_the_time_they_began(store, conn):
    conn.fetch.return_value = [{"username": "alice", "followed_at": noon()}]

    assert await store.followers_of(mia()) == [{"username": "alice", "followed_at": noon()}]
    assert said(conn.fetch) == ("SELECT username, followed_at FROM remote_outboxes.follow "
                                "WHERE actor_url = $1 ORDER BY username",
                                (mia(),))


async def test_what_somebody_received_is_known_for_each_of_them(store, conn):
    conn.fetch.return_value = [{"username": "alice", "object_key": "https://n/1"}]

    assert await store.received_by(["alice", "bob"], ["https://n/1"]) == {("alice", "https://n/1")}
    assert said(conn.fetch) == ("SELECT username, object_key FROM remote_outboxes.received "
                                "WHERE username = ANY($1::text[]) AND object_key = ANY($2::text[])",
                                (["alice", "bob"], ["https://n/1"]))


async def test_one_profile_out_of_several_is_enough(store, conn):
    assert await store.profile_of_one(["alice", "bob"]) is None
    assert said(conn.fetchrow) == ("SELECT username, document FROM remote_outboxes.profile "
                                   "WHERE username = ANY($1::text[]) ORDER BY username LIMIT 1",
                                   (["alice", "bob"],))


async def test_the_storage_says_when_it_is_not_there_yet(monkeypatch):
    monkeypatch.setattr(storage_module, "_instance", None)

    with pytest.raises(RuntimeError):
        await storage_module.storage()

