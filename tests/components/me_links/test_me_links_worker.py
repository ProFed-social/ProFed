# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio
import pytest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from profed.components.me_links import worker
from profed.components.me_links.fetch import Page


NOW = datetime(2026, 8, 30, 12, 0, tzinfo=timezone.utc)

ACTOR = "https://p.test/users/alice"
PROFILE = "https://p.test/@alice"
LINK = "https://a.test/"


def _queue(*items):
    queue = asyncio.Queue()
    for item in items:
        queue.put_nowait(item)
    return queue


def _page(state, links=(), **rest):
    return Page(state, list(links), **rest)


def _published(fake_bus):
    return [(msg["event_type"], msg["object_id"]) for msg in fake_bus.topic("me_links").published]


def _claims(fake_bus):
    return [(msg["event_type"], msg["payload"]) for msg in fake_bus.topic("me_link_resolution").published]


def _payloads(fake_bus):
    return [msg["payload"] for msg in fake_bus.topic("me_links").published]


async def _record(component, state, checked_at, stable_since, next_due_at, etag=None, content_hash=None, cycle=0):
    await component.record_verification(ACTOR,
                                        LINK,
                                        state,
                                        cycle,
                                        checked_at,
                                        stable_since,
                                        next_due_at,
                                        None,
                                        etag,
                                        content_hash)


async def _step(fake_bus, component, page, now=NOW):
    async def _perform(*args, **kwargs):
        return page

    with patch.object(worker.fetch, "perform", _perform), \
         patch.object(worker.instance_key, "signer", lambda: None), \
         patch.object(worker, "datetime", _clock(now)):
        return await worker.step((ACTOR, LINK), _queue(PROFILE))


def _clock(now):
    class Clock:
        @staticmethod
        def now(tz=None):
            return now

    return Clock


async def _check(page, fake_bus, component, now=NOW):
    async def _perform(*args, **kwargs):
        return page

    with patch.object(worker.fetch, "perform", _perform), \
         patch.object(worker.instance_key, "signer", lambda: None):
        return await worker.check(ACTOR, PROFILE, LINK, now, 0)


@pytest.mark.asyncio
async def test_a_page_pointing_back_verifies_the_link(fake_bus, component):
    await _check(_page("read", [PROFILE]), fake_bus, component)

    assert _published(fake_bus) == [("verified", f"{ACTOR}|{LINK}")]


@pytest.mark.asyncio
async def test_a_page_without_the_link_stays_unverified(fake_bus, component):
    await _check(_page("read", ["https://p.test/@bob"]), fake_bus, component)

    assert _published(fake_bus) == [("unverified", f"{ACTOR}|{LINK}")]


@pytest.mark.asyncio
async def test_a_missing_page_is_gone(fake_bus, component):
    await _check(_page("gone"), fake_bus, component)

    assert _published(fake_bus) == [("gone", f"{ACTOR}|{LINK}")]


@pytest.mark.asyncio
async def test_a_failed_request_publishes_nothing(fake_bus, component):
    assert await _check(_page("failed"), fake_bus, component) is False
    assert _published(fake_bus) == []


@pytest.mark.asyncio
async def test_an_unchanged_page_keeps_the_previous_state(fake_bus, component):
    await _record(component, "verified", NOW - timedelta(days=2), NOW - timedelta(days=2), NOW, '"abc"', "hash")

    await _check(_page("unchanged"), fake_bus, component)

    assert _published(fake_bus) == [("verified", f"{ACTOR}|{LINK}")]


@pytest.mark.asyncio
async def test_an_unchanged_page_keeps_its_stability(fake_bus, component):
    stable_since = NOW - timedelta(days=20)
    await _record(component, "verified", NOW - timedelta(days=2), stable_since, NOW, '"abc"', "hash")

    await _check(_page("unchanged"), fake_bus, component)

    assert fake_bus.topic("me_links").published[0]["payload"]["stable_since"] == stable_since.isoformat()


@pytest.mark.asyncio
async def test_a_page_with_the_same_etag_keeps_its_stability(fake_bus, component):
    stable_since = NOW - timedelta(days=20)
    await _record(component, "verified", NOW - timedelta(days=2), stable_since, NOW, '"abc"', "hash")

    await _check(_page("read", [PROFILE], etag='"abc"'), fake_bus, component)

    assert fake_bus.topic("me_links").published[0]["payload"]["stable_since"] == stable_since.isoformat()


@pytest.mark.asyncio
async def test_a_changed_page_starts_its_stability_anew(fake_bus, component):
    await _record(component, "verified", NOW - timedelta(days=2), NOW - timedelta(days=20), NOW, '"abc"', "hash")

    await _check(_page("read", [PROFILE], etag='"different"'), fake_bus, component)

    assert fake_bus.topic("me_links").published[0]["payload"]["stable_since"] == NOW.isoformat()


@pytest.mark.asyncio
async def test_a_page_with_the_same_body_keeps_its_stability(fake_bus, component):
    stable_since = NOW - timedelta(days=20)
    await _record(component, "verified", NOW - timedelta(days=2), stable_since, NOW, None, "hash")

    await _check(_page("read", [PROFILE], content_hash="hash"), fake_bus, component)

    assert fake_bus.topic("me_links").published[0]["payload"]["stable_since"] == stable_since.isoformat()


@pytest.mark.asyncio
async def test_a_check_publishes_what_it_found(fake_bus, component):
    await _check(_page("read", [PROFILE], etag='"abc"'), fake_bus, component)

    payload = fake_bus.topic("me_links").published[0]["payload"]

    assert payload["etag"] == '"abc"'
    assert payload["checked_at"] == NOW.isoformat()


@pytest.mark.asyncio
async def test_a_check_writes_nothing_itself(fake_bus, component):
    await _check(_page("read", [PROFILE]), fake_bus, component)

    assert await component.verification(ACTOR, LINK) is None


@pytest.mark.asyncio
async def test_a_step_without_a_previous_check_looks_at_the_page(fake_bus, component):
    async def _perform(*args, **kwargs):
        return _page("read", [PROFILE])

    with patch.object(worker.fetch, "perform", _perform), \
         patch.object(worker.instance_key, "signer", lambda: None):
        await worker.step((ACTOR, LINK), _queue(PROFILE))

    assert len(fake_bus.topic("me_links").published) == 1


@pytest.mark.asyncio
async def test_a_finished_check_does_not_ask_to_come_back(fake_bus, component):
    async def _perform(*args, **kwargs):
        return _page("read", [PROFILE])

    with patch.object(worker.fetch, "perform", _perform), \
         patch.object(worker.instance_key, "signer", lambda: None):
        assert await worker.step((ACTOR, LINK), _queue(PROFILE)) is None


@pytest.mark.asyncio
async def test_a_step_on_a_fresh_check_does_nothing(fake_bus, component):
    now = datetime.now(timezone.utc)
    await _record(component, "verified", now, now, now + timedelta(days=1))

    assert await worker.step((ACTOR, LINK), _queue(PROFILE)) is None


@pytest.mark.asyncio
async def test_a_failed_step_asks_to_come_back(fake_bus, component):
    async def _perform(*args, **kwargs):
        return _page("failed")

    with patch.object(worker.fetch, "perform", _perform), \
         patch.object(worker.instance_key, "signer", lambda: None):
        assert await worker.step((ACTOR, LINK), _queue(PROFILE)) == 300.0


@pytest.mark.asyncio
async def test_a_step_without_a_profile_url_does_nothing(fake_bus, component):
    assert await worker.step((ACTOR, LINK), _queue()) is None
    assert fake_bus.topic("me_links").published == []


@pytest.mark.asyncio
async def test_the_published_event_carries_the_profile_url(fake_bus, component):
    await _check(_page("read", [PROFILE]), fake_bus, component)

    assert fake_bus.topic("me_links").published[0]["payload"]["profile_url"] == PROFILE


LOCAL_LINK = "https://example.com/@bob"


async def _check_local(fake_bus, component, now=NOW):
    async def _never(*args, **kwargs):
        raise AssertionError("a local link must not be fetched")

    with patch.object(worker.fetch, "perform", _never), \
         patch.object(worker.instance_key, "signer", lambda: None):
        return await worker.check(ACTOR, PROFILE, LOCAL_LINK, now, 0)


@pytest.mark.asyncio
async def test_a_local_link_that_points_back_is_verified(fake_bus, component):
    await component.replace_links("https://example.com/actors/bob", LOCAL_LINK, [PROFILE])

    await _check_local(fake_bus, component)

    assert _published(fake_bus) == [("verified", worker.link_id(ACTOR, LOCAL_LINK))]


@pytest.mark.asyncio
async def test_a_local_link_that_does_not_point_back_is_unverified(fake_bus, component):
    await component.replace_links("https://example.com/actors/bob", LOCAL_LINK, ["https://elsewhere.test/"])

    await _check_local(fake_bus, component)

    assert _published(fake_bus) == [("unverified", worker.link_id(ACTOR, LOCAL_LINK))]


@pytest.mark.asyncio
async def test_an_unchanged_local_link_keeps_its_stability(fake_bus, component):
    await component.replace_links("https://example.com/actors/bob", LOCAL_LINK, [PROFILE])
    page = await worker._local_page(LOCAL_LINK)
    stable_since = NOW - timedelta(days=5)
    await component.record_verification(ACTOR,
                                        LOCAL_LINK,
                                        "verified",
                                        0,
                                        NOW - timedelta(days=5),
                                        stable_since,
                                        NOW,
                                        None,
                                        None,
                                        page.content_hash)

    await _check_local(fake_bus, component)

    assert fake_bus.topic("me_links").published[0]["payload"]["stable_since"] == stable_since.isoformat()


def test_an_unclaimed_link_starts_at_the_first_attempt(component):
    assert worker.next_attempt(None, 0, NOW) == 0


def test_a_claim_of_an_older_cycle_does_not_block_the_next_one(component):
    assert worker.next_attempt({"cycle": 0, "attempt": 2, "claimed_at": NOW}, 1, NOW) == 0


def test_a_live_claim_of_the_same_cycle_blocks(component):
    assert worker.next_attempt({"cycle": 1, "attempt": 0, "claimed_at": NOW - timedelta(minutes=1)}, 1, NOW) is None


def test_an_expired_claim_is_taken_over_at_the_next_attempt(component):
    assert worker.next_attempt({"cycle": 1, "attempt": 0, "claimed_at": NOW - timedelta(hours=1)}, 1, NOW) == 1


def test_a_claim_of_a_later_cycle_blocks(component):
    assert worker.next_attempt({"cycle": 2, "attempt": 0, "claimed_at": NOW - timedelta(hours=1)}, 1, NOW) is None


@pytest.mark.asyncio
async def test_only_one_instance_wins_a_claim(component, fake_bus):
    assert await worker.claimed(ACTOR, LINK, 0, 0) is True
    assert await worker.claimed(ACTOR, LINK, 0, 0) is False
    assert await worker.claimed(ACTOR, LINK, 0, 1) is True
    assert _claims(fake_bus) == [("claimed", {"cycle": 0, "attempt": 0}), ("claimed", {"cycle": 0, "attempt": 1})]


@pytest.mark.asyncio
async def test_the_claim_is_keyed_on_the_actor_as_well_as_the_link(component, fake_bus):
    assert await worker.claimed(ACTOR, LINK, 0, 0) is True
    assert await worker.claimed("https://p.test/users/bob", LINK, 0, 0) is True


@pytest.mark.asyncio
async def test_an_unknown_link_is_claimed_before_it_is_fetched(fake_bus, component):
    await _step(fake_bus, component, _page("read", [PROFILE]))

    assert _claims(fake_bus) == [("claimed", {"cycle": 0, "attempt": 0})]
    assert _published(fake_bus) == [("verified", f"{ACTOR}|{LINK}")]


@pytest.mark.asyncio
async def test_a_due_link_is_claimed_for_the_next_cycle(fake_bus, component):
    await _record(component, "verified", NOW - timedelta(days=2), NOW - timedelta(days=2), NOW, cycle=3)

    await _step(fake_bus, component, _page("read", [PROFILE]))

    assert _claims(fake_bus) == [("claimed", {"cycle": 4, "attempt": 0})]
    assert _payloads(fake_bus)[0]["cycle"] == 4


@pytest.mark.asyncio
async def test_a_link_another_instance_holds_is_not_fetched(fake_bus, component):
    await component.record_claim(ACTOR, LINK, 0, 0, NOW - timedelta(minutes=1))

    await _step(fake_bus, component, _page("read", [PROFILE]))

    assert _claims(fake_bus) == []
    assert _published(fake_bus) == []


@pytest.mark.asyncio
async def test_an_abandoned_claim_is_taken_over(fake_bus, component):
    await component.record_claim(ACTOR, LINK, 0, 0, NOW - timedelta(hours=1))

    await _step(fake_bus, component, _page("read", [PROFILE]))

    assert _claims(fake_bus) == [("claimed", {"cycle": 0, "attempt": 1})]
    assert _published(fake_bus) == [("verified", f"{ACTOR}|{LINK}")]


@pytest.mark.asyncio
async def test_a_lost_claim_fetches_nothing(fake_bus, component):
    await worker.claimed(ACTOR, LINK, 0, 0)

    assert await _step(fake_bus, component, _page("read", [PROFILE])) is None
    assert _published(fake_bus) == []


@pytest.mark.asyncio
async def test_a_check_carries_the_configured_size_limit(fake_bus, component):
    seen = {}

    async def _perform(url, known=None, sign=None, max_bytes=None):
        seen["max_bytes"] = max_bytes
        return _page("read", [PROFILE])

    with patch.object(worker.fetch, "perform", _perform), \
         patch.object(worker.instance_key, "signer", lambda: None):
        await worker.check(ACTOR, PROFILE, LINK, NOW, 0)

    assert seen["max_bytes"] == 8388608

