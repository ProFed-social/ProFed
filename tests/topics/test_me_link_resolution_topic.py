# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from profed.topics.common import resolution_states
from profed.topics.link_preview_resolution_topic import resolution_id as link_preview_resolution_id
from profed.topics.me_link_resolution_topic import (resolution_id,
                                                    validate_me_link_resolution_event,
                                                    validate_me_link_resolution_snapshot_item)
from profed.topics.me_links_topic import link_id


ACTOR = "https://p.test/users/alice"
LINK = "https://a.test/"


def test_a_claim_passes():
    assert (validate_me_link_resolution_event("attempting", {"cycle": 0, "attempt": 0}) ==
            {"cycle": 0, "attempt": 0, "next_due_at": None})


def test_the_whole_resolution_vocabulary_lives_on_the_topic():
    assert all(validate_me_link_resolution_event(state, {"cycle": 0, "attempt": 0}) is not None
               for state in resolution_states())


def test_an_unknown_verb_is_rejected():
    assert validate_me_link_resolution_event("verified", {"cycle": 0, "attempt": 0}) is None


def test_an_event_without_counters_starts_at_zero():
    assert validate_me_link_resolution_event("attempting", {}) == {"cycle": 0, "attempt": 0, "next_due_at": None}


def test_a_result_carries_the_next_turn():
    assert (validate_me_link_resolution_event("failed", {"next_due_at": "2026-12-09T10:00:00+00:00"}) ==
            {"cycle": 0, "attempt": 0, "next_due_at": "2026-12-09T10:00:00+00:00"})


def test_a_negative_counter_is_rejected():
    assert validate_me_link_resolution_event("attempting", {"cycle": -1, "attempt": 0}) is None


def test_no_snapshot_item_is_accepted():
    assert validate_me_link_resolution_snapshot_item({"cycle": 0, "attempt": 0}) is None


def test_a_claim_is_named_after_the_verification_it_belongs_to():
    assert link_id(ACTOR, LINK) == f"{ACTOR}|{LINK}"


def test_every_attempt_of_every_cycle_gets_its_own_key():
    assert len({resolution_id(ACTOR, LINK, cycle, attempt, "attempting")
                for cycle in range(3)
                for attempt in range(3)}) == 9


def test_every_state_of_an_attempt_gets_its_own_key():
    assert len({resolution_id(ACTOR, LINK, 0, 0, state) for state in resolution_states()}) == len(resolution_states())


def test_two_actors_linking_the_same_page_claim_separately():
    assert (resolution_id(ACTOR, LINK, 0, 0, "attempting") !=
            resolution_id("https://p.test/users/bob", LINK, 0, 0, "attempting"))


def test_the_same_url_as_a_me_link_and_as_a_post_link_does_not_share_a_claim():
    assert resolution_id(ACTOR, LINK, 0, 0, "attempting") != link_preview_resolution_id(LINK, 0, 0, "attempting")

