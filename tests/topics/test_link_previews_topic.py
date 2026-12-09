# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from profed.topics.common import resolution_states
from profed.topics.link_preview_resolution_topic import resolution_id, validate_link_preview_resolution_event
from profed.topics.link_previews_topic import (check_states,
                                               preview_states,
                                               validate_link_previews_event,
                                               validate_link_previews_snapshot_item)


LINK = "https://news.example/a"


def a_result(**extra) -> dict:
    return {"checked_at": "2026-12-04T12:00:00+00:00", "stable_since": "2026-12-01T12:00:00+00:00", **extra}


def test_every_check_state_is_a_preview_state():
    assert check_states() < preview_states()
    assert preview_states() - check_states() == {"deleted"}


def test_a_result_keeps_its_card_and_its_validators():
    event = validate_link_previews_event("fetched", a_result(card={"type": "link", "title": "T"}, etag='"a"'))

    assert event is not None
    assert event["card"] == {"type": "link", "title": "T"}
    assert event["etag"] == '"a"'


def test_a_result_without_a_card_says_so():
    event = validate_link_previews_event("absent", a_result())

    assert event is not None
    assert event["card"] is None


def test_a_result_carries_no_schedule_and_no_counters():
    fields = {"checked_at", "stable_since", "card", "last_modified", "etag", "content_hash"}

    assert set(validate_link_previews_event("fetched", a_result()) or {}) == fields


def test_a_result_without_a_check_time_is_rejected():
    assert validate_link_previews_event("fetched", {"stable_since": "2026-12-01T12:00:00+00:00"}) is None
    assert validate_link_previews_event("fetched", {"checked_at": "2026-12-04T12:00:00+00:00"}) is None


def test_a_deletion_needs_no_payload():
    assert validate_link_previews_event("deleted", {}) == {}


def test_an_unknown_verb_is_rejected():
    assert validate_link_previews_event("verified", a_result()) is None


def test_a_snapshot_item_is_validated_like_a_result():
    assert validate_link_previews_snapshot_item(a_result()) is not None
    assert validate_link_previews_snapshot_item({}) is None


def test_a_resolution_event_carries_its_cycle_and_attempt():
    assert (validate_link_preview_resolution_event("attempting", {"cycle": 1, "attempt": 2}) ==
            {"cycle": 1, "attempt": 2, "next_due_at": None})


def test_an_event_without_counters_starts_at_zero():
    assert validate_link_preview_resolution_event("attempting", {}) == {"cycle": 0, "attempt": 0, "next_due_at": None}


def test_a_result_carries_the_next_turn():
    turn = "2026-12-09T10:00:00+00:00"

    assert (validate_link_preview_resolution_event("succeeded", {"next_due_at": turn}) ==
            {"cycle": 0, "attempt": 0, "next_due_at": turn})


def test_a_negative_counter_is_rejected():
    assert validate_link_preview_resolution_event("attempting", {"cycle": 0, "attempt": -1}) is None


def test_the_whole_resolution_vocabulary_lives_on_the_topic():
    assert all(validate_link_preview_resolution_event(state, {"cycle": 0, "attempt": 0}) is not None
               for state in resolution_states())


def test_a_content_verb_does_not_live_on_the_resolution_topic():
    assert validate_link_preview_resolution_event("fetched", {"cycle": 0, "attempt": 0}) is None


def test_the_resolution_key_is_the_same_on_every_instance():
    assert resolution_id(LINK, 3, 1, "attempting") == resolution_id(LINK, 3, 1, "attempting")


def test_the_resolution_key_separates_url_cycle_attempt_and_state():
    assert len({resolution_id(LINK, 0, 0, "attempting"),
                resolution_id(LINK, 0, 1, "attempting"),
                resolution_id(LINK, 1, 0, "attempting"),
                resolution_id(LINK, 0, 0, "succeeded"),
                resolution_id("https://news.example/b", 0, 0, "attempting")}) == 5


def test_a_fragment_in_the_url_cannot_collide_with_the_counters():
    assert resolution_id(f"{LINK}#1", 1, 1, "attempting") != resolution_id(LINK, 1, 1, "attempting")
    assert resolution_id(LINK, 1, 11, "attempting") != resolution_id(LINK, 11, 1, "attempting")

