# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncpg
import pytest

from profed.core.persistence import projections
from profed.sanitize import sanitize_as_object
from profed.util import noop


class _FakeTopic:
    async def last_snapshot(self):
        return 0, []

    def subscribe(self, last_seen=0, caught_up=None):
        async def _gen():
            if caught_up is not None:
                caught_up.set()
            if False:
                yield None
        return _gen()


class _FakeBus:
    def topic(self, name):
        return _FakeTopic()


_TOPIC = {"name": "t",
          "validate": lambda et, p: p,
          "snapshot_validate": lambda i: i}


async def _noop():
    pass


async def test_rebuild_returns_once_it_has_caught_up(monkeypatch):
    monkeypatch.setattr(projections, "message_bus", lambda: _FakeBus())

    _, rebuild, _ = projections.build_projection(topic=_TOPIC, init=_noop, on_snapshot_item=_noop, on_message_type={})
    await rebuild()


class _HealTopic:
    def __init__(self, messages):
        self.messages = messages
        self.published = []
        self._ids = set()

    async def last_snapshot(self):
        return 0, []

    def subscribe(self, last_seen=0, caught_up=None):
        async def _gen():
            for msg in self.messages:
                yield msg

        return _gen()

    def publish(self):
        return _HealPublish(self)


class _HealPublish:
    def __init__(self, topic):
        self._topic = topic

    async def __aenter__(self):
        async def _publish(event_type, object_id, payload=None, message_id=None):
            if message_id in self._topic._ids:
                return None

            self._topic._ids.add(message_id)
            self._topic.published.append({"event_type": event_type, "object_id":  object_id, "payload":    payload})

            return len(self._topic.published)
        return _publish

    async def __aexit__(self, *_):
        pass


class _HealBus:
    def __init__(self, topic):
        self._topic = topic

    def topic(self, name):
        return self._topic


_HEAL_TOPIC = {"name": "t",
               "validate": lambda et, p: p,
               "snapshot_validate": lambda i: i,
               "sanitize": sanitize_as_object,
               "correction_verb_map": {"Create": "Update", "created": "updated"}}


def _heal_projection(received):
    async def _handler(object_id, payload):
        received.append(payload)
    handle, _, _ = projections.build_projection(topic=_HEAL_TOPIC,
                                                init=_noop,
                                                on_snapshot_item=_noop,
                                                on_message_type={"created": _handler,
                                                                 "Create": _handler})
    return handle


async def test_dispatch_sanitises_and_publishes_correction(fake_bus):
    fake_bus.topic("t").messages = [(1, "created", "alice", None, {"summary": "<p>ok</p><script>s</script>"})]
    received = []

    await _heal_projection(received)()

    assert received == [{"summary": "<p>ok</p>"}]
    assert fake_bus.topic("t").published == [{"event_type": "updated",
                                              "object_id": "alice",
                                              "payload": {"summary": "<p>ok</p>"}}]


async def test_correction_maps_create_to_update(fake_bus):
    fake_bus.topic("t").messages = [(1, "Create", "n1", None, {"content": "<p>x</p><script>s</script>"})]

    await _heal_projection([])()

    assert fake_bus.topic("t").published[0]["event_type"] == "Update"


async def test_clean_payload_publishes_no_correction(fake_bus):
    fake_bus.topic("t").messages = [(1, "created", "alice", None, {"summary": "<p>clean</p>"})]

    await _heal_projection([])()

    assert fake_bus.topic("t").published == []


async def test_correction_deduped_across_instances_logs_once(fake_bus, caplog):
    fake_bus.topic("t").messages = [(1, "created", "alice", None, {"summary": "<p>ok</p><script>s</script>"})]

    with caplog.at_level("WARNING"):
        await _heal_projection([])()
        await _heal_projection([])()

    corrections = [p for p in fake_bus.topic("t").published if p["event_type"] == "updated"]
    assert len(corrections) == 1
    assert caplog.text.count("second line healed") == 1


def _verifying_projection(received, verify):
    async def _handler(object_id, payload):
        received.append(payload)

    handle, _, _ = projections.build_projection(topic=_TOPIC,
                                                init=_noop,
                                                on_snapshot_item=_noop,
                                                on_message_type={"created": _handler},
                                                verify_event=verify)

    return handle


async def test_a_rejected_event_is_not_dispatched(fake_bus):
    fake_bus.topic("t").messages = [(1, "created", "alice", None, {"v": 1})]
    received = []

    await _verifying_projection(received, lambda event_type, payload: False)()

    assert received == []


async def test_a_rejected_event_says_so_in_the_log(fake_bus, caplog):
    fake_bus.topic("t").messages = [(1, "created", "alice", None, {"v": 1})]

    with caplog.at_level("WARNING"):
        await _verifying_projection([], lambda event_type, payload: False)()

    assert "rejected" in caplog.text
    assert "alice" in caplog.text


async def test_an_accepted_event_is_dispatched_without_complaint(fake_bus, caplog):
    fake_bus.topic("t").messages = [(1, "created", "alice", None, {"v": 1})]
    received = []

    with caplog.at_level("WARNING"):
        await _verifying_projection(received, lambda event_type, payload: True)()

    assert received == [{"v": 1}]
    assert "rejected" not in caplog.text


def refusing(received, error):
    async def handler(object_id, payload):
        if object_id == "bad":
            raise error
        received.append(object_id)

    handle, _, _ = projections.build_projection(topic=_TOPIC,
                                                init=_noop,
                                                on_snapshot_item=noop,
                                                on_message_type={"Create": handler})
    return handle


@pytest.mark.parametrize("error", [ValueError(),
                                   TypeError(),
                                   AttributeError(),
                                   KeyError(),
                                   OverflowError(),
                                   RecursionError(),
                                   UnicodeEncodeError("utf-8", "x", 0, 1, "x"),
                                   asyncpg.UntranslatableCharacterError(),
                                   asyncpg.NotNullViolationError(),
                                   asyncpg.ProgramLimitExceededError()])
async def test_an_event_nobody_can_use_is_skipped(fake_bus, caplog, error):
    fake_bus.topic("t").messages = [(n, "Create", name, None, {}) for n, name in enumerate(["a", "bad", "b"], 1)]
    received = []

    await refusing(received, error)()

    assert received == ["a", "b"]
    [record] = caplog.records
    assert record.getMessage() == "t: skipping event 2, Create of bad"
    assert record.exc_info is not None


@pytest.mark.parametrize("error", [asyncpg.PostgresConnectionError(),
                                   asyncpg.InterfaceError("closed"),
                                   asyncpg.UndefinedTableError(),
                                   OSError(),
                                   RuntimeError("storage not initialised")])
async def test_trouble_that_is_not_about_the_event_is_not_hidden(fake_bus, error):
    fake_bus.topic("t").messages = [(1, "Create", "bad", None, {})]

    with pytest.raises(type(error)):
        await refusing([], error)()


async def test_an_event_that_cannot_be_validated_is_skipped(fake_bus):
    fake_bus.topic("t").messages = [(1, "Create", "a", None, {}), (2, "Create", "b", None, {"fine": True})]
    received = []

    async def handler(object_id, payload):
        received.append(object_id)

    def validate(event_type, found):
        return found if found["fine"] else None

    handle, _, _ = projections.build_projection(topic={**_TOPIC, "validate": validate},
                                                init=_noop,
                                                on_snapshot_item=noop,
                                                on_message_type={"Create": handler})
    await handle()

    assert received == ["b"]

