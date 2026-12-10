# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest
from datetime import datetime, timedelta, timezone
from profed.components.reaction_collections import resolution
from profed.components.reaction_collections import storage as storage_module
from profed.topics.common import resolution_states


NOTE = "https://remote.example/notes/7"

NOW = datetime(2026, 9, 15, 12, 0, tzinfo=timezone.utc)

LATER = NOW + timedelta(hours=1)


class FakeStorage:
    def __init__(self):
        self.recorded = []

    async def record_resolution(self,
                                object_url,
                                cycle,
                                attempt,
                                state,
                                emitted_at,
                                next_due_at,
                                stable_since,
                                content_hash):
        self.recorded.append({"object_url": object_url,
                              "cycle": cycle,
                              "attempt": attempt,
                              "state": state,
                              "emitted_at": emitted_at,
                              "next_due_at": next_due_at,
                              "stable_since": stable_since,
                              "content_hash": content_hash})


@pytest.fixture
def store():
    backup = storage_module._instance
    storage_module._instance = FakeStorage()
    yield storage_module._instance
    storage_module._instance = backup


async def _record(state, payload, object_id=NOTE, emitted_at=NOW):
    await resolution.recorded(state)(object_id, payload, emitted_at)


@pytest.mark.asyncio
async def test_a_claim_is_written_down(store):
    await _record("attempting", {"object_url": NOTE, "attempt": 0})

    assert store.recorded == [{"object_url": NOTE,
                               "cycle": 0,
                               "attempt": 0,
                               "state": "attempting",
                               "emitted_at": NOW,
                               "next_due_at": None,
                               "stable_since": None,
                               "content_hash": None}]


@pytest.mark.asyncio
async def test_a_success_carries_the_next_turn(store):
    await _record("succeeded", {"object_url": NOTE, "attempt": 0, "next_due_at": LATER.isoformat()})

    assert store.recorded[0]["state"] == "succeeded"
    assert store.recorded[0]["next_due_at"] == LATER


@pytest.mark.asyncio
async def test_a_success_carries_what_it_saw(store):
    payload = {"object_url": NOTE, "stable_since": NOW.isoformat(), "content_hash": "cafe"}

    await _record("succeeded", payload)

    assert store.recorded[0]["stable_since"] == NOW
    assert store.recorded[0]["content_hash"] == "cafe"


@pytest.mark.asyncio
async def test_a_failure_carries_its_attempt(store):
    await _record("failed", {"object_url": NOTE, "attempt": 3, "next_due_at": LATER.isoformat()})

    assert store.recorded[0]["state"] == "failed"
    assert store.recorded[0]["attempt"] == 3
    assert store.recorded[0]["next_due_at"] == LATER


@pytest.mark.asyncio
async def test_every_result_of_the_resolution_vocabulary_is_written_down(store):
    for state in resolution_states():
        await _record(state, {"object_url": NOTE, "cycle": 1, "attempt": 0})

    assert {row["state"] for row in store.recorded} == resolution_states()
    assert resolution.handle_events.verbs == resolution_states()


@pytest.mark.asyncio
async def test_a_report_carries_its_round(store):
    await _record("succeeded", {"object_url": NOTE, "cycle": 4, "attempt": 0})

    assert store.recorded[0]["cycle"] == 4


@pytest.mark.asyncio
async def test_the_object_comes_from_the_payload_not_the_subject(store):
    await _record("attempting", {"object_url": NOTE}, object_id="something-else")

    assert store.recorded[0]["object_url"] == NOTE

