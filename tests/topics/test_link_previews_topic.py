# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from profed.topics.link_preview_resolution_topic import claim_id, validate_link_preview_resolution_event
from profed.topics.link_previews_topic import (check_states,
                                               preview_states,
                                               validate_link_previews_event,
                                               validate_link_previews_snapshot_item)


LINK = "https://news.example/a"


def a_result(**extra) -> dict:
    return {"checked_at": "2026-12-04T12:00:00+00:00",
            "stable_since": "2026-12-01T12:00:00+00:00",
            **extra}


def test_every_check_state_is_a_preview_state():
    assert check_states() < preview_states()
    assert preview_states() - check_states() == {"deleted"}


def test_a_result_keeps_its_card_and_its_counters():
    event = validate_link_previews_event("fetched", a_result(cycle=2,
                                                             failures=0,
                                                             card={"type": "link", "title": "T"},
                                                             etag='"a"'))

    assert event is not None
    assert event["card"] == {"type": "link", "title": "T"}
    assert event["cycle"] == 2
    assert event["etag"] == '"a"'


def test_a_result_without_counters_starts_at_zero():
    event = validate_link_previews_event("absent", a_result())

    assert event is not None
    assert (event["cycle"], event["failures"], event["card"]) == (0, 0, None)


def test_a_result_without_a_check_time_is_rejected():
    assert validate_link_previews_event("fetched", {"stable_since": "2026-12-01T12:00:00+00:00"}) is None
    assert validate_link_previews_event("fetched", a_result(cycle=-1)) is None


def test_a_deletion_needs_no_payload():
    assert validate_link_previews_event("deleted", {}) == {}


def test_an_unknown_verb_is_rejected():
    assert validate_link_previews_event("verified", a_result()) is None


def test_a_snapshot_item_is_validated_like_a_result():
    assert validate_link_previews_snapshot_item(a_result()) is not None
    assert validate_link_previews_snapshot_item({}) is None


def test_a_claim_carries_its_cycle_and_attempt():
    assert validate_link_preview_resolution_event("claimed", {"cycle": 1, "attempt": 2}) == {"cycle": 1, "attempt": 2}


def test_a_claim_without_counters_is_rejected():
    assert validate_link_preview_resolution_event("claimed", {}) is None
    assert validate_link_preview_resolution_event("claimed", {"cycle": 0, "attempt": -1}) is None


def test_only_claims_live_on_the_resolution_topic():
    assert validate_link_preview_resolution_event("fetched", {"cycle": 0, "attempt": 0}) is None


def test_the_claim_key_is_the_same_on_every_instance():
    assert claim_id(LINK, 3, 1) == claim_id(LINK, 3, 1)


def test_the_claim_key_separates_url_cycle_and_attempt():
    assert len({claim_id(LINK, 0, 0),
                claim_id(LINK, 0, 1),
                claim_id(LINK, 1, 0),
                claim_id("https://news.example/b", 0, 0)}) == 4


def test_a_fragment_in_the_url_cannot_collide_with_the_counters():
    assert claim_id(f"{LINK}#1", 1, 1) != claim_id(LINK, 1, 1)
    assert claim_id(LINK, 1, 11) != claim_id(LINK, 11, 1)

