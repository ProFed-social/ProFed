# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest
from asyncpg import InterfaceError


@pytest.mark.asyncio
async def test_publish_and_receive(topic):

    async with topic.publish() as publish:
        await publish(event_type="created", object_id="o1", payload={"x": 1})

    subscriber = topic.subscribe()

    seq, event_type, object_id, _, payload = await subscriber.__anext__()

    assert event_type == "created"
    assert object_id == "o1"
    assert payload == {"x": 1}


async def test_an_event_without_a_payload_carries_an_empty_one(topic):
    async with topic.publish() as publish:
        await publish(event_type="deleted", object_id="o1")

    assert (await topic.subscribe().__anext__())[4] == {}


@pytest.mark.parametrize("published, channel", [("publish", "public_test"),
                                                ("publish_snapshot", "public_test_snapshot")])
async def test_listeners_hear_of_what_is_written_after_the_commit(topic, db, published, channel):
    db.steps.clear()

    async with getattr(topic, published)():
        assert db.steps == []

    assert db.steps == ["commit", f"NOTIFY {channel}", "released"]


@pytest.mark.parametrize("published", ["publish", "publish_snapshot"])
async def test_a_failed_publish_is_rolled_back_and_told_to_nobody(topic, db, published):
    db.steps.clear()

    with pytest.raises(ValueError, match="broken"):
        async with getattr(topic, published)():
            raise ValueError("broken")

    assert db.steps == ["rollback", "released"]


@pytest.mark.parametrize("published", ["publish", "publish_snapshot"])
async def test_the_connection_goes_back_when_the_transaction_cannot_begin(topic, db, published):
    db.steps.clear()
    db.refuses_transactions = True

    with pytest.raises(InterfaceError):
        async with getattr(topic, published)():
            pass

    assert db.steps == ["released"]

