# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from profed.topics.link_preview_resolution_topic import claim_id as link_preview_claim_id
from profed.topics.me_link_resolution_topic import (claim_id,
                                                    validate_me_link_resolution_event,
                                                    validate_me_link_resolution_snapshot_item)
from profed.topics.me_links_topic import link_id


ACTOR = "https://p.test/users/alice"
LINK = "https://a.test/"


def test_a_claim_event_passes():
    assert validate_me_link_resolution_event("claimed", {"cycle": 0, "attempt": 0}) == {"cycle": 0, "attempt": 0}


def test_an_unknown_verb_is_rejected():
    assert validate_me_link_resolution_event("verified", {"cycle": 0, "attempt": 0}) is None


def test_a_claim_without_counters_is_rejected():
    assert validate_me_link_resolution_event("claimed", {}) is None


def test_a_negative_counter_is_rejected():
    assert validate_me_link_resolution_event("claimed", {"cycle": -1, "attempt": 0}) is None


def test_no_snapshot_item_is_accepted():
    assert validate_me_link_resolution_snapshot_item({"cycle": 0, "attempt": 0}) is None


def test_a_claim_is_named_after_the_verification_it_belongs_to():
    assert link_id(ACTOR, LINK) == f"{ACTOR}|{LINK}"


def test_every_attempt_of_every_cycle_gets_its_own_claim():
    assert len({claim_id(ACTOR, LINK, cycle, attempt) for cycle in range(3) for attempt in range(3)}) == 9


def test_two_actors_linking_the_same_page_claim_separately():
    assert claim_id(ACTOR, LINK, 0, 0) != claim_id("https://p.test/users/bob", LINK, 0, 0)


def test_the_same_url_as_a_me_link_and_as_a_post_link_does_not_share_a_claim():
    assert claim_id(ACTOR, LINK, 0, 0) != link_preview_claim_id(LINK, 0, 0)

