# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import timedelta
from profed.components.account_resolver.config import parse


def a_database() -> dict:
    return {"host": "db.test", "password": "secret"}


def test_the_cache_times_become_durations():
    parsed = parse({}, a_database())

    assert parsed["resolution_cache"] == timedelta(minutes=5)
    assert parsed["unresolved_cache"] == timedelta(days=4)


def test_a_fetched_document_may_be_as_large_as_a_link_preview():
    assert parse({}, a_database())["max_bytes"] == 8388608


def test_an_operator_can_lower_the_size_limit():
    assert parse({"max_bytes": "4096"}, a_database())["max_bytes"] == 4096


def test_the_database_defaults_are_filled_in():
    parsed = parse({}, a_database())

    assert (parsed["host"], parsed["password"], parsed["database"]) == ("db.test", "secret", "profed")

