# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from profed.topics.common import resolution_states
from profed.topics.known_server_resolution_topic import (resolution_id,
                                                         validate_known_server_resolution_event,
                                                         validate_known_server_resolution_snapshot_item)


HOST = "pleroma.test"


def test_the_whole_resolution_vocabulary_lives_on_the_topic():
    assert all(validate_known_server_resolution_event(state, {"cycle": 0, "attempt": 0}) is not None
               for state in resolution_states())


def test_an_unknown_verb_is_rejected():
    assert validate_known_server_resolution_event("updated", {"cycle": 0, "attempt": 0}) is None


def test_an_event_without_counters_starts_at_zero():
    started = {"cycle": 0, "attempt": 0, "next_due_at": None}

    assert validate_known_server_resolution_event("attempting", {}) == started


def test_a_result_carries_the_next_turn():
    turn = "2026-12-10T10:00:00+00:00"

    assert validate_known_server_resolution_event("failed", {"next_due_at": turn})["next_due_at"] == turn


def test_a_negative_counter_is_rejected():
    assert validate_known_server_resolution_event("attempting", {"attempt": -1}) is None


def test_no_snapshot_item_is_accepted():
    assert validate_known_server_resolution_snapshot_item({"cycle": 0, "attempt": 0}) is None


def test_every_attempt_of_every_cycle_gets_its_own_key():
    assert len({resolution_id(HOST, cycle, attempt, "attempting") for cycle in range(3) for attempt in range(3)}) == 9


def test_every_state_of_an_attempt_gets_its_own_key():
    keys = {resolution_id(HOST, 0, 0, state) for state in resolution_states()}

    assert len(keys) == len(resolution_states())


def test_another_host_is_another_key():
    assert resolution_id(HOST, 0, 0, "attempting") != resolution_id("mastodon.test", 0, 0, "attempting")

