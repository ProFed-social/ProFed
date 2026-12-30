# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest

from profed.topics.common import resolution_states
from profed.topics.remote_outbox_resolution_topic import (resolution_id,
                                                          validate_remote_outbox_resolution_event,
                                                          validate_remote_outbox_resolution_snapshot_item)


def mia() -> str:
    return "https://masto.example/users/mia"


def test_the_whole_resolution_vocabulary_lives_on_the_topic():
    assert all(validate_remote_outbox_resolution_event(state, {"cycle": 0, "attempt": 0}) is not None
               for state in resolution_states())


def test_an_unknown_verb_is_rejected():
    assert validate_remote_outbox_resolution_event("read", {"cycle": 0, "attempt": 0}) is None


def test_a_result_carries_the_look_and_the_next_turn():
    payload = {"cycle": 1,
               "attempt": 2,
               "looked_at": "2026-12-20T12:00:00+00:00",
               "next_due_at": "2026-12-21T12:00:00+00:00"}

    assert validate_remote_outbox_resolution_event("succeeded", payload) == payload


def test_a_negative_counter_is_rejected():
    assert validate_remote_outbox_resolution_event("attempting", {"attempt": -1}) is None


def test_no_snapshot_item_is_accepted():
    assert validate_remote_outbox_resolution_snapshot_item({"cycle": 0, "attempt": 0}) is None


@pytest.mark.parametrize("other", [("https://masto.example/users/sam", 1, 2, "failed"),
                                   (mia(), 2, 2, "failed"),
                                   (mia(), 1, 3, "failed"),
                                   (mia(), 1, 2, "attempting")])
def test_every_step_of_every_round_has_its_own_id(other):
    assert resolution_id(mia(), 1, 2, "failed") == resolution_id(mia(), 1, 2, "failed")
    assert resolution_id(mia(), 1, 2, "failed") != resolution_id(*other)

