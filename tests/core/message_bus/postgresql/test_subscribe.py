# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest
from profed.core.persistence.db_connections import held
from tests.core.message_bus.postgresql import fake_asyncpg


@pytest.mark.asyncio
async def test_messages_are_yielded_in_order(topic, db):

    db.insert_message("public.test", {"v": "a"})
    db.insert_message("public.test", {"v": "b"})
    db.insert_message("public.test", {"v": "c"})

    subscriber = topic.subscribe()

    messages = [await subscriber.__anext__(), await subscriber.__anext__(), await subscriber.__anext__(), ]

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
async def test_reconnects_after_a_dropped_connection(topic, db, monkeypatch):
    db.insert_message("public.test", {"v": "a"})
    dropped = []
    real_fetch = fake_asyncpg.FakeConnection.fetch

    async def flaky_fetch(self, query, *args):
        if "ORDER BY id" in query and not dropped:
            dropped.append(True)
            raise OSError("connection dropped")
        return await real_fetch(self, query, *args)

    monkeypatch.setattr(fake_asyncpg.FakeConnection, "fetch", flaky_fetch)

    subscriber = topic.subscribe()
    message = await subscriber.__anext__()
    assert message[4]["v"] == "a"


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


@pytest.mark.asyncio
async def test_what_a_handler_does_goes_on_the_connection_of_its_page(topic, db):
    for value in ("a", "b", "c", "d"):
        db.insert_message("public.test", {"v": value})

    subscriber = topic.subscribe()
    await subscriber.__anext__()
    taken = len(db.connections)

    for _ in range(3):
        await subscriber.__anext__()
        async with held(topic._pool):
            pass

    assert len(db.connections) == taken, \
        "a page holds one connection, so what its events do must not take one each"

