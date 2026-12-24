# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest

from profed.core.persistence.base_storage import BaseStorage


class _FakeConn:
    def __init__(self, row=None, rows=None):
        self._row = row
        self._rows = rows or []

    async def fetchrow(self, sql, *args):
        return self._row

    async def fetch(self, sql, *args):
        return self._rows


class _Acquire:
    def __init__(self, conn):
        self._conn = conn

    async def __aenter__(self):
        return self._conn

    async def __aexit__(self, *exc):
        return False


class _FakePool:
    def __init__(self, conn):
        self._conn = conn

    def acquire(self):
        return _Acquire(self._conn)


def _storage(row=None, rows=None):
    return BaseStorage(_FakePool(_FakeConn(row, rows)))


async def test_fetch_one_returns_the_row():
    assert await _storage(row={"x": 1}).fetch_one("SELECT 1") == {"x": 1}


async def test_fetch_one_returns_nothing_without_a_row():
    assert await _storage().fetch_one("SELECT 1") is None


async def test_an_expected_row_is_returned():
    assert await _storage(row={"x": 1}).expected_row("SELECT 1") == {"x": 1}


async def test_a_missing_row_that_was_expected_is_an_error():
    with pytest.raises(LookupError, match="no row for SELECT 1"):
        await _storage().expected_row("SELECT 1")


async def test_fetch_all_returns_the_rows():
    assert await _storage(rows=[{"x": 1}, {"x": 2}]).fetch_all("SELECT 1") == [{"x": 1}, {"x": 2}]

