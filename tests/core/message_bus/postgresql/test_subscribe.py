# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio

import asyncpg
import pytest

from profed.core.message_bus.postgresql import subscriber as subscriber_module
from profed.core.persistence.db_connections import DatabaseUnavailable
from tests.core.message_bus.postgresql import fake_asyncpg


@pytest.mark.asyncio
async def test_messages_are_yielded_in_order(topic, db):
    db.insert_message("public.test", {"v": "a"})
    db.insert_message("public.test", {"v": "b"})
    db.insert_message("public.test", {"v": "c"})

    subscriber = topic.subscribe()

    messages = [await subscriber.__anext__(), await subscriber.__anext__(), await subscriber.__anext__()]

    assert [m[4]["v"] for m in messages] == ["a", "b", "c"]


@pytest.mark.asyncio
async def test_existing_messages_delivered_without_notify(topic, db, drain):
    db.insert_message("public.test", {"v": "a"})
    db.insert_message("public.test", {"v": "b"})

    messages = await drain()

    assert [m[4]["v"] for m in messages] == ["a", "b"]


@pytest.mark.asyncio
async def test_listeners_registered_only_after_backlog_drained(topic, db, drain):
    db.insert_message("public.test", {"v": "a"})
    add_listener_calls = []
    original_add_listener = fake_asyncpg.FakeConnection.add_listener

    async def tracking_add_listener(self, channel, callback):
        add_listener_calls.append(channel)
        await original_add_listener(self, channel, callback)

    fake_asyncpg.FakeConnection.add_listener = tracking_add_listener

    try:
        messages = await drain()

        assert messages[0][4]["v"] == "a"
        assert len(add_listener_calls) == 1
    finally:
        fake_asyncpg.FakeConnection.add_listener = original_add_listener


@pytest.mark.asyncio
@pytest.mark.parametrize("trouble", [OSError("connection dropped"),
                                     asyncpg.ConnectionDoesNotExistError("closed in the middle of operation"),
                                     asyncpg.AdminShutdownError("terminating connection")])
async def test_reconnects_after_a_dropped_connection(topic, db, monkeypatch, trouble):
    db.insert_message("public.test", {"v": "a"})
    dropped = []
    real_fetch = fake_asyncpg.FakeConnection.fetch

    async def flaky_fetch(self, query, *args):
        if "ORDER BY id" in query and not dropped:
            dropped.append(True)
            raise trouble
        return await real_fetch(self, query, *args)

    monkeypatch.setattr(fake_asyncpg.FakeConnection, "fetch", flaky_fetch)

    subscriber = topic.subscribe()
    message = await subscriber.__anext__()
    assert message[4]["v"] == "a"


@pytest.mark.asyncio
async def test_a_connection_lost_while_listening_is_no_reason_to_stop(topic, db, monkeypatch, caplog):
    refused = []
    real_listener = fake_asyncpg.FakeConnection.add_listener

    async def flaky_listener(self, channel, callback):
        if not refused:
            refused.append(channel)
            raise asyncpg.ConnectionDoesNotExistError("closed in the middle of operation")
        await real_listener(self, channel, callback)

    monkeypatch.setattr(fake_asyncpg.FakeConnection, "add_listener", flaky_listener)
    messages = topic.subscribe()
    waiting = asyncio.create_task(anext(messages))
    while not refused:
        await asyncio.sleep(0.01)
    db.insert_message("public.test", {"v": "a"})

    assert (await asyncio.wait_for(waiting, 5))[4]["v"] == "a"
    assert "reading again" in caplog.text


@pytest.mark.asyncio
async def test_a_connection_lost_while_checking_a_gap_is_no_reason_to_stop(topic, db, monkeypatch):
    checked = []
    real_stream = subscriber_module.Stream

    async def audit() -> None:
        checked.append(True)
        if len(checked) == 1:
            raise OSError("connection dropped")

    def with_a_gap(*arguments):
        stream = real_stream(*arguments)
        stream.gap_timeout, stream.watching, stream.audit = 0.01, lambda: True, audit
        return stream

    monkeypatch.setattr(subscriber_module, "Stream", with_a_gap)
    waiting = asyncio.create_task(anext(topic.subscribe()))
    while len(checked) < 3:
        await asyncio.sleep(0.01)
    db.insert_message("public.test", {"v": "a"})

    assert (await asyncio.wait_for(waiting, 5))[4]["v"] == "a"


@pytest.mark.asyncio
@pytest.mark.parametrize("after", [0, 1])
async def test_the_subscription_ends_when_the_database_is_given_up(topic, db, monkeypatch, after):
    messages = []

    async def unavailable(self, query, *args):
        raise DatabaseUnavailable("no connection to the database within 10 s")

    async def reading() -> None:
        async for message in topic.subscribe():
            messages.append(message)
            monkeypatch.setattr(fake_asyncpg.FakeConnection, "fetch", unavailable)

    if after:
        db.insert_message("public.test", {"v": "a"})
    else:
        monkeypatch.setattr(fake_asyncpg.FakeConnection, "fetch", unavailable)

    with pytest.raises(DatabaseUnavailable):
        await asyncio.wait_for(reading(), 5)

    assert len(messages) == after


@pytest.mark.asyncio
async def test_a_backlog_larger_than_the_window_arrives_completely(topic, db, drain):
    for value in range(250):
        db.insert_message("public.test", {"v": value})

    messages = await drain()

    assert [m[4]["v"] for m in messages] == list(range(250))


@pytest.mark.asyncio
async def test_a_single_poll_reads_at_most_one_window(topic, db):
    for value in range(250):
        db.insert_message("public.test", {"v": value})
    sizes = []
    original_fetch = fake_asyncpg.FakeConnection.fetch

    async def counting_fetch(self, query, *args):
        rows = await original_fetch(self, query, *args)
        if "ORDER BY" in query:
            sizes.append(len(rows))
        return rows
    fake_asyncpg.FakeConnection.fetch = counting_fetch

    try:
        subscriber = topic.subscribe()
        await subscriber.__anext__()
    finally:
        fake_asyncpg.FakeConnection.fetch = original_fetch

    assert sizes == [200]

