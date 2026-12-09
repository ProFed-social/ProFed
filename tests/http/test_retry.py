# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime, timedelta, timezone
from profed.http import retry


NOW = datetime(2026, 8, 25, 12, 0, tzinfo=timezone.utc)


def test_the_first_attempt_waits_the_initial_interval():
    assert retry.backoff(1, {}) == retry.INITIAL_RETRY


def test_every_attempt_doubles_the_wait():
    assert retry.backoff(3, {}) == retry.INITIAL_RETRY * 4


def test_the_wait_is_capped():
    assert retry.backoff(99, {}) == retry.MAX_RETRY


def test_the_interval_is_configurable():
    assert retry.backoff(1, {"initial_retry": 10}) == 10


def test_the_multiplier_is_configurable():
    assert retry.backoff(2, {"initial_retry": 10, "retry_multiplier": 3}) == 30


def test_the_cap_is_configurable():
    assert retry.backoff(99, {"max_retry": 60}) == 60


def test_due_at_adds_the_backoff_to_the_failure():
    assert retry.due_at(NOW, 1, {"initial_retry": 60}) == NOW + timedelta(seconds=60)


def test_a_fresh_attempt_is_not_exhausted():
    assert not retry.exhausted(NOW, NOW + timedelta(seconds=10), {})


def test_an_attempt_beyond_the_total_is_exhausted():
    assert retry.exhausted(NOW, NOW + timedelta(seconds=retry.MAX_TOTAL + 1), {})


def test_the_total_is_configurable():
    assert retry.exhausted(NOW, NOW + timedelta(seconds=11), {"max_total": 10})


def test_without_a_first_attempt_nothing_is_exhausted():
    assert not retry.exhausted(None, NOW, {})


def test_a_recent_attempt_still_holds_the_lease():
    assert retry.leased(NOW, NOW + timedelta(seconds=1), {})


def test_an_old_attempt_lost_the_lease():
    assert not retry.leased(NOW, NOW + timedelta(seconds=retry.LEASE + 1), {})


def test_the_lease_is_configurable():
    assert not retry.leased(NOW, NOW + timedelta(seconds=2), {"lease": 1})


def test_without_an_attempt_there_is_no_lease():
    assert not retry.leased(None, NOW, {})


def test_a_wait_in_seconds_is_counted_from_now():
    assert retry.retry_after("120", NOW, {}) == NOW + timedelta(seconds=120)


def test_a_wait_as_a_date_is_taken_as_it_stands():
    assert retry.retry_after("Tue, 25 Aug 2026 12:30:00 GMT", NOW, {}) == NOW + timedelta(minutes=30)


def test_a_wait_in_the_past_is_now():
    assert retry.retry_after("Tue, 25 Aug 2026 11:00:00 GMT", NOW, {}) == NOW


def test_a_wait_longer_than_the_maximum_is_capped():
    assert retry.retry_after("999999", NOW, {}) == NOW + timedelta(seconds=retry.MAX_RETRY)
    assert retry.retry_after("999999", NOW, {"max_retry": 60}) == NOW + timedelta(seconds=60)


def test_a_missing_or_unreadable_wait_is_no_wait():
    assert retry.retry_after(None, NOW, {}) is None
    assert retry.retry_after("", NOW, {}) is None
    assert retry.retry_after("soon", NOW, {}) is None
    assert retry.retry_after("-30", NOW, {}) is None


def test_a_server_that_asks_for_longer_than_the_backoff_is_obeyed():
    assert retry.due_at(NOW, 1, {}, "3600") == NOW + timedelta(hours=1)


def test_a_server_that_asks_for_less_than_the_backoff_still_waits_the_backoff():
    assert retry.due_at(NOW, 1, {}, "5") == NOW + timedelta(seconds=retry.INITIAL_RETRY)


def test_a_server_that_asks_for_longer_than_the_maximum_waits_the_maximum():
    assert retry.due_at(NOW, 1, {"max_retry": 600}, "999999") == NOW + timedelta(seconds=600)


def test_a_request_nobody_answered_falls_back_to_the_backoff():
    assert retry.due_at(NOW, 2, {}, None) == retry.due_at(NOW, 2, {})

