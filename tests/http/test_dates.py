# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime, timezone
from profed.http.dates import parse_http_date


def test_a_date_in_http_form_is_read():
    assert parse_http_date("Tue, 25 Aug 2026 12:00:00 GMT") == datetime(2026, 8, 25, 12, 0, tzinfo=timezone.utc)


def test_nothing_is_no_date():
    assert parse_http_date(None) is None
    assert parse_http_date("") is None


def test_anything_that_is_not_a_date_is_no_date_either():
    assert parse_http_date("tomorrow") is None
    assert parse_http_date("Tue, 99 Aug 2026 12:00:00 GMT") is None

