# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime, timedelta, timezone
from typing import Optional

import pytest

from profed.components.api.c2s.shared.statuses.position import placed
from profed.identity import status_id


def arrival():
    return datetime(2026, 12, 30, 12, 0, 0, 345678, tzinfo=timezone.utc)


def event(published=None, arrived: Optional[datetime] = arrival(), sequence_id=7, **more):
    return {"username": "alice",
            "status_id": "https://remote/notes/1",
            **({"emitted_at": arrived.isoformat()} if arrived is not None else {}),
            "status": {"id": status_id(arrival(), sequence_id, own=False),
                       "content": "<p>hi</p>",
                       **({"created_at": published} if published is not None else {})},
            **more}


def moments_of(payload):
    return (payload["status"]["created_at"],
            payload["emitted_at"],
            datetime(1970, 1, 1, tzinfo=timezone.utc) +
            timedelta(milliseconds=int(payload["status"]["id"]) >> 19))


def at(moment):
    return moment, moment, datetime.fromisoformat(moment)


@pytest.mark.parametrize("published, moment",
                         [("2026-12-28T10:00:00Z", "2026-12-28T10:00:00.000Z"),
                          ("2026-12-28T10:00:00.123456+00:00", "2026-12-28T10:00:00.123Z"),
                          ("2026-12-28T10:00:00+02:00", "2026-12-28T08:00:00.000Z"),
                          ("2026-12-28T10:00:00", "2026-12-28T10:00:00.000Z"),
                          ("2026-12-28", "2026-12-28T00:00:00.000Z"),
                          ("2019-06-01T00:00:00Z", "2019-06-01T00:00:00.000Z"),
                          ("1970-01-01T00:00:01Z", "1970-01-01T00:00:01.000Z")])
def test_a_post_belongs_where_its_author_dated_it(published, moment):
    assert moments_of(placed(event(published), arrival())) == at(moment)


@pytest.mark.parametrize("published",
                         [None,
                          "",
                          "yesterday",
                          ["2026-12-28T10:00:00Z"],
                          "2026-12-30T12:00:01Z",
                          "2099-01-01T00:00:00Z",
                          "9999-12-31T23:59:59-14:00",
                          "1970-01-01T00:00:00.000Z",
                          "1969-12-31T23:59:59Z",
                          "0001-01-01T00:00:00+14:00"])
def test_without_a_usable_date_a_post_belongs_where_it_arrived(published):
    assert moments_of(placed(event(published), arrival())) == at("2026-12-30T12:00:00.345Z")


def test_an_event_that_does_not_say_when_it_arrived_counts_from_its_place_on_the_bus():
    assert (moments_of(placed(event("2099-01-01T00:00:00Z", arrived=None), arrival() + timedelta(hours=1))) ==
            at("2026-12-30T13:00:00.345Z"))


def test_the_place_on_the_bus_does_not_matter_when_the_event_says_when_it_arrived():
    assert (moments_of(placed(event("2099-01-01T00:00:00Z"), arrival() + timedelta(hours=1))) ==
            at("2026-12-30T12:00:00.345Z"))


def test_a_post_has_the_same_place_however_late_it_arrives():
    late = arrival() + timedelta(days=3)

    assert (moments_of(placed(event("2026-12-28T10:00:00Z"), arrival())) ==
            moments_of(placed(event("2026-12-28T10:00:00Z", arrived=late), late)))


def test_of_two_posts_from_the_same_moment_the_first_one_seen_comes_first():
    def number(sequence_id):
        return int(placed(event("2026-12-28T10:00:00Z", sequence_id=sequence_id), arrival())["status"]["id"])

    assert number(7) < number(8)


def test_nobody_gets_ahead_of_a_post_that_arrives_later():
    def number(published, arrived):
        return int(placed(event(published, arrived=arrived), arrived)["status"]["id"])

    later = number("2026-12-30T12:00:01Z", arrival() + timedelta(seconds=2))

    assert all(number(published, arrival()) < later
               for published in ("2099-01-01T00:00:00Z", "1969-01-01T00:00:00Z", "2019-06-01T00:00:00Z", None))


def test_everything_else_in_the_event_stays_and_the_event_itself_is_not_changed():
    payload = event("2026-12-28T10:00:00Z", visibility="direct", recipients=["https://example.com/actors/alice"])
    before = {**payload, "status": {**payload["status"]}}
    result = placed(payload, arrival())

    assert payload == before
    assert {**result, "emitted_at": payload["emitted_at"], "status": payload["status"]} == payload
    assert result["status"]["content"] == "<p>hi</p>"

