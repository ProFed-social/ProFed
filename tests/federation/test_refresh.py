# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from profed.federation.refresh import carried, modified_at, next_look_at, refresh_interval, stable_since
from profed.http.dates import parse_http_date


NOW = datetime(2026, 8, 30, 12, 0, tzinfo=timezone.utc)

CONFIG = {"min_wait": timedelta(days=1), "max_wait": timedelta(days=30), "ramp": timedelta(days=90)}


def _days(count):
    return NOW - timedelta(days=count)


def test_a_fresh_page_gets_the_minimum_interval():
    assert refresh_interval(timedelta(0), CONFIG) == timedelta(days=1)


def test_an_old_page_gets_the_maximum_interval():
    assert refresh_interval(timedelta(days=90), CONFIG) == timedelta(days=30)


def test_a_page_older_than_the_ramp_stays_at_the_maximum():
    assert refresh_interval(timedelta(days=365), CONFIG) == timedelta(days=30)


def test_the_interval_grows_with_the_age():
    assert refresh_interval(timedelta(days=45), CONFIG) > refresh_interval(timedelta(days=7), CONFIG)


def test_a_valid_http_date_is_parsed():
    assert parse_http_date("Sat, 30 Aug 2026 08:00:00 GMT") is not None


def test_nonsense_is_no_http_date():
    assert parse_http_date("gestern") is None


def test_a_missing_http_date_is_none():
    assert parse_http_date(None) is None


def test_the_last_modified_header_gives_the_age():
    row = {"last_modified": "Sat, 23 Aug 2026 12:00:00 GMT", "stable_since": _days(1)}

    assert modified_at(row, NOW) == datetime(2026, 8, 23, 12, 0, tzinfo=timezone.utc)


def test_a_last_modified_in_the_future_is_ignored():
    row = {"last_modified": "Sun, 30 Aug 2027 12:00:00 GMT", "stable_since": _days(5)}

    assert modified_at(row, NOW) == _days(5)


def test_without_last_modified_the_stability_counts():
    assert modified_at({"stable_since": _days(5)}, NOW) == _days(5)


@dataclass
class Seen:
    state: str
    last_modified: str | None = None
    etag: str | None = None
    content_hash: str | None = None


def known(since=5, **rest) -> dict:
    return {"stable_since": _days(since), "last_modified": None, "etag": None, "content_hash": None, **rest}


def test_what_is_seen_for_the_first_time_is_stable_since_now():
    assert stable_since(Seen("read", etag='"a"', content_hash="h"), None, NOW) == NOW


@pytest.mark.parametrize("state", ["unchanged", "failed", "not_found", "tombstone"])
def test_a_look_that_read_nothing_keeps_the_stability(state):
    assert stable_since(Seen(state), known(), NOW) == _days(5)


@pytest.mark.parametrize("seen, before", [({"etag": '"a"', "content_hash": "new"},
                                           {"etag": '"a"', "content_hash": "old"}),
                                          ({"etag": '"b"', "content_hash": "same"},
                                           {"etag": '"a"', "content_hash": "same"})])
def test_the_same_etag_or_the_same_body_keeps_the_stability(seen, before):
    assert stable_since(Seen("read", **seen), known(**before), NOW) == _days(5)


@pytest.mark.parametrize("seen, before", [({"etag": '"b"', "content_hash": "new"},
                                           {"etag": '"a"', "content_hash": "old"}),
                                          ({}, {})])
def test_everything_else_restarts_the_stability(seen, before):
    assert stable_since(Seen("read", **seen), known(**before), NOW) == NOW


def test_what_was_seen_is_carried_to_the_next_look():
    seen = Seen("read", last_modified="Sun, 30 Aug 2026 08:00:00 GMT", etag='"b"', content_hash="new")
    before = known(etag='"a"', content_hash="old")

    assert carried(seen, before, NOW) == {"checked_at": NOW.isoformat(),
                                          "stable_since": NOW.isoformat(),
                                          "last_modified": "Sun, 30 Aug 2026 08:00:00 GMT",
                                          "etag": '"b"',
                                          "content_hash": "new"}


def test_what_was_not_seen_again_stays_as_it_was():
    before = known(last_modified="Sat, 01 Aug 2026 08:00:00 GMT", etag='"a"', content_hash="old")

    assert carried(Seen("not_found"), before, NOW) == {"checked_at": NOW.isoformat(),
                                                       "stable_since": _days(5).isoformat(),
                                                       "last_modified": "Sat, 01 Aug 2026 08:00:00 GMT",
                                                       "etag": '"a"',
                                                       "content_hash": "old"}


def test_a_fresh_page_is_looked_at_again_after_the_minimum_wait():
    assert next_look_at(Seen("read"), None, NOW, CONFIG) == NOW + timedelta(days=1)


def test_a_stable_page_is_looked_at_later_than_a_fresh_one():
    assert next_look_at(Seen("unchanged"), known(60), NOW, CONFIG) > next_look_at(Seen("read"), None, NOW, CONFIG)


def test_the_age_a_page_states_counts_for_the_next_look():
    stated = Seen("read", last_modified="Sun, 31 May 2026 12:00:00 GMT")

    assert next_look_at(stated, None, NOW, CONFIG) == NOW + timedelta(days=30)


def test_the_age_a_page_stated_before_still_counts():
    before = known(0, last_modified="Sun, 31 May 2026 12:00:00 GMT")

    assert next_look_at(Seen("unchanged"), before, NOW, CONFIG) == NOW + timedelta(days=30)

