# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest
from datetime import datetime, timedelta, timezone
from profed.components.known_servers import projection


NOW = datetime(2026, 9, 13, 12, 0, tzinfo=timezone.utc)

HOST = "pleroma.test"


def _payload(**rest):
    return {"checked_at": NOW.isoformat(), "stable_since": NOW.isoformat(), **rest}


@pytest.mark.asyncio
async def test_a_discovered_host_is_remembered(component):
    await projection.discovered(HOST, {})

    assert component.hosts == {HOST}


@pytest.mark.asyncio
async def test_our_own_host_is_not_remembered(component):
    await projection.discovered("example.com", {})

    assert component.hosts == set()


@pytest.mark.asyncio
async def test_an_update_records_the_check(component):
    await projection.checked(HOST, _payload(etag='"a"'))

    assert component.checks[HOST]["checked_at"] == NOW
    assert component.checks[HOST]["etag"] == '"a"'


@pytest.mark.asyncio
async def test_the_age_of_the_document_is_kept(component):
    await projection.checked(HOST, _payload(stable_since=(NOW - timedelta(days=90)).isoformat()))

    assert component.checks[HOST]["stable_since"] == NOW - timedelta(days=90)


@pytest.mark.asyncio
async def test_the_row_carries_no_schedule_and_no_counters(component):
    await projection.checked(HOST, _payload())

    assert set(component.checks[HOST]) == {"host",
                                           "checked_at",
                                           "stable_since",
                                           "last_modified",
                                           "etag",
                                           "content_hash"}


@pytest.mark.asyncio
async def test_a_lost_host_is_no_longer_scheduled(component):
    await projection.discovered(HOST, {})

    await projection.lost(HOST, {})

    assert component.hosts == set()


@pytest.mark.asyncio
async def test_a_lost_host_keeps_what_was_known_about_it(component):
    await projection.checked(HOST, _payload(etag='"a"'))

    await projection.lost(HOST, {})

    assert component.checks[HOST]["etag"] == '"a"'

