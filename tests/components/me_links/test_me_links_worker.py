# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio
import pytest
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch
from profed.components.me_links import worker
from profed.components.me_links.fetch import Page
from profed.topics.me_link_resolution_topic import resolution_id


NOW = datetime(2026, 8, 30, 12, 0, tzinfo=timezone.utc)

ACTOR = "https://p.test/users/alice"
PROFILE = "https://p.test/@alice"
LINK = "https://a.test/"
LOCAL_LINK = "https://example.com/@bob"


def _page(state, links=(), **rest):
    return Page(state, list(links), **rest)


def _published(fake_bus):
    return [(msg["event_type"], msg["object_id"]) for msg in fake_bus.topic("me_links").published]


def _payloads(fake_bus):
    return [msg["payload"] for msg in fake_bus.topic("me_links").published]


def _rounds(fake_bus):
    return [(msg["event_type"], msg["object_id"], msg["payload"]["cycle"], msg["payload"]["attempt"])
            for msg in fake_bus.topic("me_link_resolution").published]


async def _record(component, checked_at, stable_since, etag=None, content_hash=None, link_url=LINK):
    await component.record_verification(ACTOR, link_url, "verified", checked_at, stable_since, None, etag, content_hash)


def _fetching(page):
    return patch.object(worker.fetch, "perform", AsyncMock(return_value=page))


async def _look(page, link_url=LINK):
    with _fetching(page), patch.object(worker.instance_key, "signer", lambda: "signed"):
        return await worker.look({"actor_url": ACTOR, "profile_url": PROFILE, "link_url": link_url}, NOW)


async def _step(page):
    with _fetching(page), patch.object(worker.instance_key, "signer", lambda: None):
        await worker.step(f"{ACTOR}|{LINK}", asyncio.Queue())


async def test_a_page_pointing_back_verifies_the_link(fake_bus, component):
    await _look(_page("read", [PROFILE]))

    assert _published(fake_bus) == [("verified", f"{ACTOR}|{LINK}")]


async def test_a_page_without_the_link_stays_unverified(fake_bus, component):
    await _look(_page("read", ["https://p.test/@bob"]))

    assert _published(fake_bus) == [("unverified", f"{ACTOR}|{LINK}")]


@pytest.mark.parametrize("owner, state", [(ACTOR, "verified"), ("https://p.test/users/bob", "unverified")])
async def test_a_page_pointing_to_a_former_address_counts_while_it_is_ours(fake_bus, component, owner, state):
    await component.remember_profile(owner, "https://p.test/@former_")

    await _look(_page("read", ["https://p.test/@former_"]))

    assert _published(fake_bus) == [(state, f"{ACTOR}|{LINK}")]


@pytest.mark.parametrize("state", ["not_found", "tombstone"])
async def test_a_missing_page_is_gone_and_the_outcome_says_how(fake_bus, component, state):
    outcome = await _look(_page(state))

    assert _published(fake_bus) == [("gone", f"{ACTOR}|{LINK}")]
    assert outcome.state == state


@pytest.mark.parametrize("state", ["failed", "unchanged"])
async def test_a_look_that_saw_no_page_publishes_nothing(fake_bus, component, state):
    outcome = await _look(_page(state))

    assert (_published(fake_bus), outcome.state) == ([], state)


async def test_the_pause_a_server_asks_for_is_passed_on(fake_bus, component):
    assert (await _look(_page("failed", retry_after="3600"))).retry_after == "3600"


async def test_a_fresh_page_is_looked_at_again_after_the_minimum_wait(fake_bus, component):
    assert (await _look(_page("read", [PROFILE]))).next_due_at == NOW + timedelta(days=1)


async def test_a_page_that_has_not_changed_for_long_is_looked_at_later(fake_bus, component):
    await _record(component, NOW - timedelta(days=45), NOW - timedelta(days=45), content_hash="hash")

    assert (await _look(_page("read", [PROFILE], content_hash="hash"))).next_due_at > NOW + timedelta(days=10)


async def test_an_unchanged_page_keeps_the_age_it_had(fake_bus, component):
    await _record(component, NOW - timedelta(days=40), NOW - timedelta(days=45), '"abc"', "hash")

    assert (await _look(_page("unchanged"))).next_due_at > NOW + timedelta(days=10)


async def test_a_page_with_the_same_etag_keeps_its_stability(fake_bus, component):
    await _record(component, NOW - timedelta(days=2), NOW - timedelta(days=20), '"abc"', "hash")

    await _look(_page("read", [PROFILE], etag='"abc"'))

    assert _payloads(fake_bus)[0]["stable_since"] == (NOW - timedelta(days=20)).isoformat()


async def test_a_verification_carries_what_was_found_and_no_schedule(fake_bus, component):
    await _look(_page("read", [PROFILE], etag='"abc"', content_hash="hash"))

    assert _payloads(fake_bus) == [{"profile_url": PROFILE,
                                    "checked_at": NOW.isoformat(),
                                    "stable_since": NOW.isoformat(),
                                    "last_modified": None,
                                    "etag": '"abc"',
                                    "content_hash": "hash"}]


async def test_a_look_writes_nothing_itself(fake_bus, component):
    await _look(_page("read", [PROFILE]))

    assert await component.verification(ACTOR, LINK) is None


async def test_the_request_carries_what_is_known_the_key_and_the_size_limit(fake_bus, component):
    await _record(component, NOW, NOW, '"abc"')

    with _fetching(_page("unchanged")) as perform, patch.object(worker.instance_key, "signer", lambda: "signed"):
        await worker.look({"actor_url": ACTOR, "profile_url": PROFILE, "link_url": LINK}, NOW)

    [link_url, known, sign, max_bytes] = perform.await_args.args
    assert (link_url, known["etag"], sign, max_bytes) == (LINK, '"abc"', "signed", 8388608)


async def _look_locally():
    with patch.object(worker.fetch, "perform", AsyncMock(side_effect=AssertionError("not to be fetched"))):
        return await worker.look({"actor_url": ACTOR, "profile_url": PROFILE, "link_url": LOCAL_LINK}, NOW)


@pytest.mark.parametrize("links, state", [([PROFILE], "verified"), (["https://elsewhere.test/"], "unverified")])
async def test_a_local_link_is_checked_without_a_request(fake_bus, component, links, state):
    await component.replace_links("https://example.com/actors/bob", LOCAL_LINK, links)

    await _look_locally()

    assert _published(fake_bus) == [(state, f"{ACTOR}|{LOCAL_LINK}")]


async def test_an_unchanged_local_link_keeps_its_stability(fake_bus, component):
    await component.replace_links("https://example.com/actors/bob", LOCAL_LINK, [PROFILE])
    await _record(component,
                  NOW - timedelta(days=5),
                  NOW - timedelta(days=5),
                  content_hash=(await worker.local_page(LOCAL_LINK)).content_hash,
                  link_url=LOCAL_LINK)

    await _look_locally()

    assert _payloads(fake_bus)[0]["stable_since"] == (NOW - timedelta(days=5)).isoformat()


async def test_a_link_is_claimed_looked_at_and_reported(fake_bus, component):
    await component.replace_links(ACTOR, PROFILE, [LINK])

    await _step(_page("read", [PROFILE]))

    assert _rounds(fake_bus) == [("attempting", f"{ACTOR}|{LINK}", 0, 0), ("succeeded", f"{ACTOR}|{LINK}", 0, 0)]
    assert _published(fake_bus) == [("verified", f"{ACTOR}|{LINK}")]


async def test_only_one_instance_wins_a_claim(fake_bus, component):
    await component.replace_links(ACTOR, PROFILE, [LINK])

    await _step(_page("read", [PROFILE]))
    await _step(_page("read", [PROFILE]))

    assert len(_published(fake_bus)) == 1


async def test_a_claim_is_known_by_the_actor_and_the_link(fake_bus, component):
    await worker.resolved("attempting", f"{ACTOR}|https://a.test/?a=1|2", {"cycle": 3, "attempt": 1})

    assert fake_bus.topic("me_link_resolution")._published_ids == {
        resolution_id(ACTOR, "https://a.test/?a=1|2", 3, 1, "attempting")}


async def test_a_link_the_actor_dropped_is_not_claimed(fake_bus, component):
    await _step(_page("read", [PROFILE]))

    assert (_rounds(fake_bus), _published(fake_bus)) == ([], [])

