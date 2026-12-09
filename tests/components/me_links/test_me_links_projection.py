# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest
from datetime import datetime, timedelta, timezone
from profed.components.me_links import projection
from profed.topics.me_links_topic import CHECK_STATES


NOW = datetime(2026, 8, 30, 12, 0, tzinfo=timezone.utc)

ACTOR = "https://p.test/users/alice"
PROFILE = "https://p.test/@alice"
LINK = "https://a.test/"
EDGE = f"{ACTOR}|{LINK}"


def _payload(checked_at=NOW, stable_since=NOW, **rest):
    return dict({"profile_url": PROFILE,
                 "checked_at": checked_at.isoformat(),
                 "stable_since": stable_since.isoformat()},
                **rest)


@pytest.mark.asyncio
async def test_a_verified_event_becomes_a_row(component):
    await projection._checked("verified")(EDGE, _payload())

    assert (await component.verification(ACTOR, LINK))["state"] == "verified"


@pytest.mark.asyncio
async def test_an_unverified_event_becomes_a_row(component):
    await projection._checked("unverified")(EDGE, _payload())

    assert (await component.verification(ACTOR, LINK))["state"] == "unverified"


@pytest.mark.asyncio
async def test_a_gone_event_becomes_a_row(component):
    await projection._checked("gone")(EDGE, _payload())

    assert (await component.verification(ACTOR, LINK))["state"] == "gone"


@pytest.mark.asyncio
async def test_the_freshness_headers_are_kept(component):
    await projection._checked("verified")(EDGE, _payload(etag='"abc"', content_hash="hash"))

    stored = await component.verification(ACTOR, LINK)

    assert stored["etag"] == '"abc"'
    assert stored["content_hash"] == "hash"


@pytest.mark.asyncio
async def test_the_row_carries_no_schedule_of_its_own(component):
    await projection._checked("verified")(EDGE, _payload())

    assert set(await component.verification(ACTOR, LINK)) == {"actor_url",
                                                              "link_url",
                                                              "state",
                                                              "checked_at",
                                                              "stable_since",
                                                              "last_modified",
                                                              "etag",
                                                              "content_hash"}


@pytest.mark.asyncio
async def test_the_time_of_the_look_and_the_age_of_the_page_are_kept(component):
    await projection._checked("verified")(EDGE, _payload(stable_since=NOW - timedelta(days=60)))

    stored = await component.verification(ACTOR, LINK)

    assert (stored["checked_at"], stored["stable_since"]) == (NOW, NOW - timedelta(days=60))


@pytest.mark.asyncio
async def test_a_later_event_replaces_the_earlier_one(component):
    await projection._checked("verified")(EDGE, _payload())

    await projection._checked("unverified")(EDGE, _payload(checked_at=NOW + timedelta(days=2)))

    assert (await component.verification(ACTOR, LINK))["state"] == "unverified"


@pytest.mark.asyncio
async def test_a_deleted_event_removes_the_row(component):
    await projection._checked("verified")(EDGE, _payload())

    await projection._deleted(EDGE, {})

    assert await component.verification(ACTOR, LINK) is None


@pytest.mark.asyncio
async def test_deleting_an_unknown_row_is_harmless(component):
    await projection._deleted(EDGE, {})

    assert await component.verification(ACTOR, LINK) is None


def test_every_check_result_has_a_handler():
    assert set(projection.HANDLERS) >= CHECK_STATES


def test_the_deletion_has_a_handler():
    assert "deleted" in projection.HANDLERS


@pytest.mark.asyncio
async def test_a_round_in_an_older_event_is_simply_ignored(component):
    await projection._checked("verified")(EDGE, dict(_payload(), cycle=4))

    assert "cycle" not in await component.verification(ACTOR, LINK)

