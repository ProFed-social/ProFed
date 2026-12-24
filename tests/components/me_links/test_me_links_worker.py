# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio
import pytest
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch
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


def _a_claim(state, cycle=0, attempt=0, attempted_at=NOW, next_due_at=None, first_attempt_at=NOW) -> dict:
    return {"actor_url": ACTOR,
            "link_url": LINK,
            "cycle": cycle,
            "attempt": attempt,
            "state": state,
            "first_attempt_at": first_attempt_at,
            "attempted_at": attempted_at,
            "settled_at": None if state == "attempting" else attempted_at,
            "next_due_at": next_due_at}


def _published(fake_bus):
    return [(msg["event_type"], msg["object_id"]) for msg in fake_bus.topic("me_links").published]


def _claims(fake_bus):
    return [(msg["event_type"], msg["payload"]) for msg in fake_bus.topic("me_link_resolution").published]


def _rounds(fake_bus):
    return [(state, payload["cycle"], payload["attempt"]) for state, payload in _claims(fake_bus)]


def _turns(fake_bus):
    return [payload["next_due_at"] for _, payload in _claims(fake_bus)]


def _payloads(fake_bus):
    return [msg["payload"] for msg in fake_bus.topic("me_links").published]


async def _record(component, state, checked_at, stable_since, etag=None, content_hash=None, link_url=LINK):
    await component.record_verification(ACTOR, link_url, state, checked_at, stable_since, None, etag, content_hash)


async def _recorded_claim(component, state, cycle=0, attempt=0, logged_at=NOW, next_due_at=None):
    await component.record_resolution(ACTOR, LINK, cycle, attempt, "attempting", logged_at, None)

    if state != "attempting":
        await component.record_resolution(ACTOR, LINK, cycle, attempt, state, logged_at, next_due_at)


def _clock(now):
    class Clock:
        @staticmethod
        def now(tz=None):
            return now

    return Clock


async def _step(fake_bus, component, page, now=NOW, profile_url=PROFILE):
    async def _perform(*args, **kwargs):
        return page

    with patch.object(worker.fetch, "perform", _perform), \
         patch.object(worker.instance_key, "signer", lambda: None), \
         patch.object(worker, "datetime", _clock(now)):
        return await worker.step((ACTOR, LINK), _queue(profile_url) if profile_url else _queue())


async def _check(page, fake_bus, component, now=NOW, cycle=0, attempt=0, first_attempt_at=NOW):
    async def _perform(*args, **kwargs):
        return page

    with patch.object(worker.fetch, "perform", _perform), \
         patch.object(worker.instance_key, "signer", lambda: None):
        return await worker.check(ACTOR, PROFILE, LINK, now, cycle, attempt, first_attempt_at)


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
    await _check(_page("not_found"), fake_bus, component)

    assert _published(fake_bus) == [("gone", f"{ACTOR}|{LINK}")]


@pytest.mark.asyncio
async def test_a_removed_page_is_gone_as_well(fake_bus, component):
    await _check(_page("tombstone"), fake_bus, component)

    assert _published(fake_bus) == [("gone", f"{ACTOR}|{LINK}")]


@pytest.mark.asyncio
async def test_the_process_topic_tells_the_two_apart(fake_bus, component):
    await _check(_page("not_found"), fake_bus, component)
    await _check(_page("tombstone"), fake_bus, component)

    assert [state for state, _ in _claims(fake_bus)] == ["not_found", "tombstone"]


@pytest.mark.asyncio
async def test_a_failed_request_publishes_nothing(fake_bus, component):
    await _check(_page("failed"), fake_bus, component)

    assert _published(fake_bus) == []


@pytest.mark.asyncio
async def test_a_failed_request_is_still_reported_as_failed(fake_bus, component):
    await _check(_page("failed"), fake_bus, component)

    assert _rounds(fake_bus) == [("failed", 0, 0)]


@pytest.mark.asyncio
async def test_a_failure_is_retried_after_the_shared_initial_wait(fake_bus, component):
    await _check(_page("failed"), fake_bus, component)

    assert _turns(fake_bus) == [(NOW + timedelta(minutes=5)).isoformat()]


@pytest.mark.asyncio
async def test_a_later_attempt_waits_longer(fake_bus, component):
    await _check(_page("failed"), fake_bus, component, attempt=1)
    await _check(_page("failed"), fake_bus, component, attempt=4)

    assert _turns(fake_bus) == [(NOW + timedelta(minutes=10)).isoformat(), (NOW + timedelta(minutes=80)).isoformat()]


@pytest.mark.asyncio
async def test_a_server_that_asks_for_a_pause_gets_it(fake_bus, component):
    await _check(_page("failed", retry_after="3600"), fake_bus, component)

    assert _turns(fake_bus) == [(NOW + timedelta(hours=1)).isoformat()]


@pytest.mark.asyncio
async def test_a_server_that_asks_for_less_than_our_backoff_waits_our_backoff(fake_bus, component):
    await _check(_page("failed", retry_after="5"), fake_bus, component)

    assert _turns(fake_bus) == [(NOW + timedelta(minutes=5)).isoformat()]


@pytest.mark.asyncio
async def test_a_link_that_has_failed_for_too_long_waits_like_a_fresh_one(fake_bus, component):
    await _check(_page("failed"), fake_bus, component, attempt=7, first_attempt_at=NOW - timedelta(days=3))

    assert _turns(fake_bus) == [(NOW + timedelta(days=1)).isoformat()]


@pytest.mark.asyncio
async def test_everything_else_is_reported_as_succeeded(fake_bus, component):
    await _check(_page("read", [PROFILE]), fake_bus, component)

    assert [state for state, _ in _claims(fake_bus)] == ["succeeded"]


@pytest.mark.asyncio
async def test_a_fresh_page_is_looked_at_again_after_the_minimum_wait(fake_bus, component):
    await _check(_page("read", [PROFILE]), fake_bus, component)

    assert _turns(fake_bus) == [(NOW + timedelta(days=1)).isoformat()]


@pytest.mark.asyncio
async def test_a_page_that_has_not_changed_for_long_is_looked_at_later(fake_bus, component):
    await _record(component, "verified", NOW - timedelta(days=45), NOW - timedelta(days=45), content_hash="hash")

    await _check(_page("read", [PROFILE], content_hash="hash"), fake_bus, component)

    assert _turns(fake_bus)[0] > (NOW + timedelta(days=10)).isoformat()


@pytest.mark.asyncio
async def test_the_verification_is_published_before_the_result_of_the_attempt(fake_bus, component):
    order = []

    with patch.object(worker, "_publish_result", AsyncMock(side_effect=lambda *a: order.append("content"))), \
         patch.object(worker, "resolved", AsyncMock(side_effect=lambda *a: order.append("result"))):
        await _check(_page("read", [PROFILE]), fake_bus, component)

    assert order == ["content", "result"]


@pytest.mark.asyncio
async def test_an_unchanged_page_publishes_nothing_but_the_result(fake_bus, component):
    await _record(component, "verified", NOW - timedelta(days=2), NOW - timedelta(days=2), '"abc"', "hash")

    await _check(_page("unchanged"), fake_bus, component)

    assert _published(fake_bus) == []
    assert [state for state, _ in _claims(fake_bus)] == ["succeeded"]


@pytest.mark.asyncio
async def test_an_unchanged_page_keeps_the_age_it_had(fake_bus, component):
    await _record(component, "verified", NOW - timedelta(days=2), NOW - timedelta(days=45), '"abc"', "hash")

    await _check(_page("unchanged"), fake_bus, component)

    assert _turns(fake_bus)[0] > (NOW + timedelta(days=10)).isoformat()


@pytest.mark.asyncio
async def test_the_next_turn_is_counted_from_the_look_not_from_the_last_verification(fake_bus, component):
    await _record(component, "verified", NOW - timedelta(days=40), NOW - timedelta(days=60), '"abc"', "hash")

    await _check(_page("unchanged"), fake_bus, component)

    assert _turns(fake_bus)[0] > NOW.isoformat()


@pytest.mark.asyncio
async def test_a_page_with_the_same_etag_keeps_its_stability(fake_bus, component):
    stable_since = NOW - timedelta(days=20)
    await _record(component, "verified", NOW - timedelta(days=2), stable_since, '"abc"', "hash")

    await _check(_page("read", [PROFILE], etag='"abc"'), fake_bus, component)

    assert _payloads(fake_bus)[0]["stable_since"] == stable_since.isoformat()


@pytest.mark.asyncio
async def test_a_changed_page_starts_its_stability_anew(fake_bus, component):
    await _record(component, "verified", NOW - timedelta(days=2), NOW - timedelta(days=20), '"abc"', "hash")

    await _check(_page("read", [PROFILE], etag='"different"'), fake_bus, component)

    assert _payloads(fake_bus)[0]["stable_since"] == NOW.isoformat()


@pytest.mark.asyncio
async def test_a_page_with_the_same_body_keeps_its_stability(fake_bus, component):
    stable_since = NOW - timedelta(days=20)
    await _record(component, "verified", NOW - timedelta(days=2), stable_since, None, "hash")

    await _check(_page("read", [PROFILE], content_hash="hash"), fake_bus, component)

    assert _payloads(fake_bus)[0]["stable_since"] == stable_since.isoformat()


@pytest.mark.asyncio
async def test_a_check_publishes_what_it_found(fake_bus, component):
    await _check(_page("read", [PROFILE], etag='"abc"'), fake_bus, component)

    payload = _payloads(fake_bus)[0]

    assert payload["etag"] == '"abc"'
    assert payload["checked_at"] == NOW.isoformat()


@pytest.mark.asyncio
async def test_a_verification_carries_no_schedule_of_its_own(fake_bus, component):
    await _check(_page("read", [PROFILE]), fake_bus, component)

    assert set(_payloads(fake_bus)[0]) == {"profile_url",
                                           "checked_at",
                                           "stable_since",
                                           "last_modified",
                                           "etag",
                                           "content_hash"}


@pytest.mark.asyncio
async def test_a_check_writes_nothing_itself(fake_bus, component):
    await _check(_page("read", [PROFILE]), fake_bus, component)

    assert await component.verification(ACTOR, LINK) is None


@pytest.mark.asyncio
async def test_a_step_without_a_previous_check_looks_at_the_page(fake_bus, component):
    await _step(fake_bus, component, _page("read", [PROFILE]))

    assert len(fake_bus.topic("me_links").published) == 1


@pytest.mark.asyncio
async def test_a_step_never_asks_to_come_back(fake_bus, component):
    assert await _step(fake_bus, component, _page("read", [PROFILE])) is None
    assert await _step(fake_bus, component, _page("failed")) is None


@pytest.mark.asyncio
async def test_a_step_on_a_link_that_waits_for_its_turn_does_nothing(fake_bus, component):
    await _recorded_claim(component, "succeeded", next_due_at=NOW + timedelta(days=1))

    await _step(fake_bus, component, _page("read", [PROFILE]))

    assert _claims(fake_bus) == []
    assert _published(fake_bus) == []


@pytest.mark.asyncio
async def test_a_step_without_a_profile_url_does_nothing(fake_bus, component):
    await _step(fake_bus, component, _page("read", [PROFILE]), profile_url=None)

    assert fake_bus.topic("me_links").published == []


@pytest.mark.asyncio
async def test_the_published_event_carries_the_profile_url(fake_bus, component):
    await _check(_page("read", [PROFILE]), fake_bus, component)

    assert _payloads(fake_bus)[0]["profile_url"] == PROFILE


LOCAL_LINK = "https://example.com/@bob"


async def _check_local(fake_bus, component, now=NOW):
    async def _never(*args, **kwargs):
        raise AssertionError("a local link must not be fetched")

    with patch.object(worker.fetch, "perform", _never), \
         patch.object(worker.instance_key, "signer", lambda: None):
        return await worker.check(ACTOR, PROFILE, LOCAL_LINK, now, 0, 0, now)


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
                                        NOW - timedelta(days=5),
                                        stable_since,
                                        None,
                                        None,
                                        page.content_hash)

    await _check_local(fake_bus, component)

    assert _payloads(fake_bus)[0]["stable_since"] == stable_since.isoformat()


def test_a_link_nobody_claimed_starts_the_first_round(component):
    assert worker.next_round(None, NOW) == (0, 0)


def test_a_claim_somebody_still_holds_blocks(component):
    assert worker.next_round(_a_claim("attempting", attempted_at=NOW - timedelta(minutes=1)), NOW) is None


def test_a_claim_nobody_finished_is_taken_over_at_the_next_attempt(component):
    assert worker.next_round(_a_claim("attempting", cycle=1, attempted_at=NOW - timedelta(hours=1)), NOW) == (1, 1)


def test_a_settled_round_that_waits_for_its_turn_blocks(component):
    assert worker.next_round(_a_claim("succeeded", cycle=1, next_due_at=NOW + timedelta(seconds=1)), NOW) is None


def test_a_settled_round_whose_turn_has_come_opens_the_next(component):
    assert worker.next_round(_a_claim("succeeded", cycle=1, next_due_at=NOW), NOW) == (2, 0)
    assert worker.next_round(_a_claim("gone", cycle=1, next_due_at=NOW), NOW) == (2, 0)


def test_a_failure_is_retried_in_the_round_it_belongs_to(component):
    assert worker.next_round(_a_claim("failed", cycle=1, attempt=2, next_due_at=NOW), NOW) == (1, 3)


def test_a_round_that_ran_out_of_time_starts_over(component):
    spent = _a_claim("failed", cycle=1, attempt=9, next_due_at=NOW, first_attempt_at=NOW - timedelta(days=3))

    assert worker.next_round(spent, NOW) == (2, 0)


def test_the_round_of_a_claim_keeps_the_time_it_started(component):
    started = NOW - timedelta(hours=2)

    assert worker.started_at(_a_claim("failed", cycle=1, first_attempt_at=started), 1, NOW) == started


def test_a_new_round_starts_its_own_clock(component):
    assert worker.started_at(_a_claim("succeeded", cycle=1, first_attempt_at=NOW - timedelta(hours=2)), 2, NOW) == NOW
    assert worker.started_at(None, 0, NOW) == NOW


@pytest.mark.asyncio
async def test_only_one_instance_wins_a_claim(component, fake_bus):
    assert await worker.resolved("attempting", ACTOR, LINK, 0, 0) is True
    assert await worker.resolved("attempting", ACTOR, LINK, 0, 0) is False
    assert await worker.resolved("attempting", ACTOR, LINK, 0, 1) is True
    assert _rounds(fake_bus) == [("attempting", 0, 0), ("attempting", 0, 1)]
    assert _turns(fake_bus) == [None, None]


@pytest.mark.asyncio
async def test_the_claim_is_keyed_on_the_actor_as_well_as_the_link(component, fake_bus):
    assert await worker.resolved("attempting", ACTOR, LINK, 0, 0) is True
    assert await worker.resolved("attempting", "https://p.test/users/bob", LINK, 0, 0) is True


@pytest.mark.asyncio
async def test_an_unknown_link_is_claimed_before_it_is_fetched(fake_bus, component):
    await _step(fake_bus, component, _page("read", [PROFILE]))

    assert _rounds(fake_bus) == [("attempting", 0, 0), ("succeeded", 0, 0)]
    assert _published(fake_bus) == [("verified", f"{ACTOR}|{LINK}")]


@pytest.mark.asyncio
async def test_a_due_link_is_claimed_for_the_next_cycle(fake_bus, component):
    await _recorded_claim(component, "succeeded", cycle=3, next_due_at=NOW - timedelta(hours=1))

    await _step(fake_bus, component, _page("read", [PROFILE]))

    assert _rounds(fake_bus) == [("attempting", 4, 0), ("succeeded", 4, 0)]


@pytest.mark.asyncio
async def test_a_link_another_instance_holds_is_not_fetched(fake_bus, component):
    await _recorded_claim(component, "attempting", logged_at=NOW - timedelta(minutes=1))

    await _step(fake_bus, component, _page("read", [PROFILE]))

    assert _claims(fake_bus) == []
    assert _published(fake_bus) == []


@pytest.mark.asyncio
async def test_an_abandoned_claim_is_taken_over(fake_bus, component):
    await _recorded_claim(component, "attempting", logged_at=NOW - timedelta(hours=1))

    await _step(fake_bus, component, _page("read", [PROFILE]))

    assert _rounds(fake_bus) == [("attempting", 0, 1), ("succeeded", 0, 1)]
    assert _published(fake_bus) == [("verified", f"{ACTOR}|{LINK}")]


@pytest.mark.asyncio
async def test_a_lost_claim_fetches_nothing(fake_bus, component):
    await worker.resolved("attempting", ACTOR, LINK, 0, 0)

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
        await worker.check(ACTOR, PROFILE, LINK, NOW, 0, 0, NOW)

    assert seen["max_bytes"] == 8388608


@pytest.mark.asyncio
async def test_the_claim_waits_its_own_moment_before_it_is_written(fake_bus):
    seen = []

    async def _spread():
        seen.append(len(fake_bus.topic("me_link_resolution").published))

    with patch.object(worker, "claim_spread", _spread):
        assert await worker.resolved("attempting", ACTOR, LINK, 0, 0)

    assert seen == [0]


@pytest.mark.asyncio
@pytest.mark.parametrize("owner, state", [(ACTOR, "verified"), ("https://p.test/users/bob", "unverified")])
async def test_a_page_pointing_to_a_former_address_counts_while_it_is_ours(fake_bus, component, owner, state):
    await component.remember_profile(owner, "https://p.test/@former_")

    await _check(_page("read", ["https://p.test/@former_"]), fake_bus, component)

    assert _published(fake_bus) == [(state, f"{ACTOR}|{LINK}")]

