# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio

import pytest
from _fakes.message_bus import FakeMessageBus, FakeTopic
from profed.core.message_bus.tick import TICK, Ticker, keep_ticking, tick_source


def _ticks(topic):
    return [m for m in topic.published if m["event_type"] == TICK]


def _history(topic, *ids):
    topic.messages = [(rid, "created", f"o{rid}", None, {}) for rid in ids]

    return topic


async def _for_a_moment(running):
    with pytest.raises(asyncio.TimeoutError):
        await asyncio.wait_for(running, 0.05)


async def _tracked(topic):
    ticker = Ticker(topic, interval=10)
    await _for_a_moment(ticker.run())

    return ticker


class BrokenPublisher(FakeTopic):
    def publish(self):
        raise ConnectionError("cannot publish")


class BrokenSubscription(FakeTopic):
    def subscribe(self, last_seen=0, caught_up=None):
        async def generator():
            raise ConnectionError("cannot subscribe")
            yield

        return generator()


@pytest.mark.asyncio
async def test_no_tick_without_events():
    topic = FakeTopic()
    ticker = Ticker(topic, interval=10)

    await ticker.emit_tick_if_pending()

    assert _ticks(topic) == []


@pytest.mark.asyncio
async def test_tick_emitted_when_head_advanced():
    topic = FakeTopic()
    ticker = Ticker(topic, interval=10)

    ticker.observe(5, "created")
    await ticker.emit_tick_if_pending()

    assert len(_ticks(topic)) == 1


@pytest.mark.asyncio
async def test_no_tick_when_already_ticked():
    topic = FakeTopic()
    ticker = Ticker(topic, interval=10)

    ticker.observe(5, "created")
    ticker.observe(6, TICK)
    await ticker.emit_tick_if_pending()

    assert _ticks(topic) == []


@pytest.mark.asyncio
async def test_repeated_emit_dedups_to_one_tick():
    topic = FakeTopic()
    ticker = Ticker(topic, interval=10)

    ticker.observe(5, "created")
    await ticker.emit_tick_if_pending()
    await ticker.emit_tick_if_pending()

    assert len(_ticks(topic)) == 1


@pytest.mark.asyncio
async def test_new_tick_after_new_event():
    topic = FakeTopic()
    ticker = Ticker(topic, interval=10)

    ticker.observe(5, "created")
    await ticker.emit_tick_if_pending()

    ticker.observe(6, TICK)
    ticker.observe(7, "created")
    await ticker.emit_tick_if_pending()

    assert len(_ticks(topic)) == 2


@pytest.mark.asyncio
async def test_the_ticker_starts_at_the_head_of_the_topic():
    topic = _history(FakeTopic(), 1, 2, 3)

    await _tracked(topic)

    assert topic.subscribed_from == 3


@pytest.mark.asyncio
async def test_a_history_ending_in_a_tick_does_not_make_the_ticker_tick():
    topic = _history(FakeTopic(), 1, 2, 3)
    topic.messages.append((4, TICK, "", None, {}))

    ticker = await _tracked(topic)
    await ticker.emit_tick_if_pending()

    assert _ticks(topic) == []


@pytest.mark.asyncio
async def test_events_left_after_the_last_tick_make_a_restarted_ticker_tick():
    topic = _history(FakeTopic(), 1, 2)
    topic.messages += [(3, TICK, "", None, {}), (4, "cv_changed", "o4", None, {})]

    ticker = await _tracked(topic)
    await ticker.emit_tick_if_pending()

    assert len(_ticks(topic)) == 1


async def published(topic, event_type, message_id=None):
    async with topic.publish() as publish:
        return await publish(event_type, "christof", {}, message_id=message_id)


@pytest.mark.asyncio
async def test_a_restarted_ticker_ticks_again():
    topic = FakeTopic()
    first = Ticker(topic, interval=10)
    first.observe(await published(topic, "created"), "created")
    await first.emit_tick_if_pending()

    restarted = await _tracked(topic)
    restarted.observe(await published(topic, "cv_changed"), "cv_changed")
    await restarted.emit_tick_if_pending()

    assert len(_ticks(topic)) == 2


@pytest.mark.asyncio
async def test_a_ticker_whose_tick_exists_already_catches_up_with_the_topic():
    topic = FakeTopic()
    await published(topic, TICK, tick_source().message_id(0))
    ticker = Ticker(topic, interval=10)

    ticker.observe(await published(topic, "cv_changed"), "cv_changed")
    await ticker.emit_tick_if_pending()
    await ticker.emit_tick_if_pending()

    assert len(_ticks(topic)) == 2


@pytest.mark.asyncio
async def test_the_ticker_learns_the_head_before_the_last_tick():
    topic = _history(FakeTopic(), 1, 2)
    asked = []
    head, last_of = topic.head, topic.last_of

    async def recorded_head():
        asked.append("head")
        return await head()

    async def recorded_last_of(event_type):
        asked.append(event_type)
        return await last_of(event_type)

    topic.head, topic.last_of = recorded_head, recorded_last_of
    await _tracked(topic)

    assert asked == ["head", TICK]


@pytest.mark.asyncio
async def test_an_event_after_the_head_still_makes_the_ticker_tick():
    topic = _history(FakeTopic(), 1, 2, 3)

    ticker = await _tracked(topic)
    ticker.observe(4, "created")
    await ticker.emit_tick_if_pending()

    assert len(_ticks(topic)) == 1


def _arriving(topic, event_type):
    history = topic.head

    async def head():
        known = await history()
        topic.messages.append((known + 1, event_type, "christof", None, {}))
        return known

    topic.head = head

    return topic


@pytest.mark.asyncio
async def test_a_running_ticker_ticks_after_its_interval():
    topic = _arriving(FakeTopic(), "created")

    await _for_a_moment(Ticker(topic, interval=0.001).run())

    assert len(_ticks(topic)) == 1


@pytest.mark.asyncio
async def test_a_ticker_that_cannot_publish_ends():
    with pytest.raises(ConnectionError, match="cannot publish"):
        await asyncio.wait_for(Ticker(_arriving(BrokenPublisher(), "created"), interval=0.001).run(), 1)


@pytest.mark.asyncio
async def test_a_ticker_that_cannot_read_its_topic_ends():
    with pytest.raises(ConnectionError, match="cannot subscribe"):
        await asyncio.wait_for(Ticker(BrokenSubscription(), interval=10).run(), 1)


def _bus(**topics):
    bus = FakeMessageBus()
    bus._topics.update(topics)

    return bus


@pytest.mark.asyncio
async def test_one_broken_topic_ends_the_ticking_of_all():
    with pytest.raises(ConnectionError, match="cannot subscribe"):
        await asyncio.wait_for(keep_ticking(_bus(users=FakeTopic(), person=BrokenSubscription()),
                                            {},
                                            ["users", "person"]),
                               1)


@pytest.mark.asyncio
@pytest.mark.parametrize("settings, ticks",
                         [({"tick_interval": "0.001"}, 1),
                          ({"tick_interval": "10", "tick_interval_users": "0.001"}, 1),
                          ({"tick_interval": "0.001", "tick_interval_users": "10"}, 0),
                          ({"tick_interval": "0"}, 0),
                          ({}, 0)])
async def test_the_interval_comes_from_the_configuration(settings, ticks):
    users = _arriving(FakeTopic(), "created")

    await _for_a_moment(keep_ticking(_bus(users=users), settings, ["users"]))

    assert len(_ticks(users)) == ticks

