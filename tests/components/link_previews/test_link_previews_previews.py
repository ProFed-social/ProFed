# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest
from datetime import datetime, timedelta, timezone
from profed.components.link_previews import previews


LINK = "https://news.example/a"

NOW = datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc)


def a_card() -> dict:
    return {"version": "1.0", "type": "link", "title": "Ein Titel"}


def a_result(**extra) -> dict:
    return {"cycle": 0,
            "failures": 0,
            "checked_at": NOW.isoformat(),
            "stable_since": NOW.isoformat(),
            **extra}


def a_message(event_type, payload, sequence_id=1):
    return (sequence_id, event_type, LINK, NOW, payload)


async def handle(event_type, payload):
    await previews.handlers()[event_type](LINK, payload)


@pytest.mark.asyncio
async def test_a_fetched_card_is_stored_with_its_cycle(component):
    await handle("fetched", a_result(cycle=3, card=a_card(), etag='"a"', content_hash="h"))

    row = component.previews[LINK]
    assert (row["state"], row["cycle"], row["card"], row["etag"]) == ("fetched", 3, a_card(), '"a"')


@pytest.mark.asyncio
async def test_a_fresh_card_is_due_after_the_minimum_wait(component):
    await handle("fetched", a_result(card=a_card()))

    assert component.previews[LINK]["next_due_at"] == NOW + timedelta(hours=1)


@pytest.mark.asyncio
async def test_a_card_of_a_page_that_has_not_changed_for_long_is_due_later(component):
    await handle("fetched", a_result(card=a_card(), stable_since=(NOW - timedelta(days=90)).isoformat()))

    assert component.previews[LINK]["next_due_at"] > NOW + timedelta(days=7)


@pytest.mark.asyncio
async def test_a_tombstone_carries_no_card_and_its_own_expiry(component):
    await handle("absent", a_result())

    row = component.previews[LINK]
    assert (row["state"], row["card"]) == ("absent", None)
    assert row["next_due_at"] == NOW + timedelta(days=1)


@pytest.mark.asyncio
async def test_a_tombstone_outlives_a_stale_card(component):
    await handle("absent", a_result())
    absent = component.previews[LINK]["next_due_at"]
    await handle("fetched", a_result(card=a_card()))

    assert absent > component.previews[LINK]["next_due_at"]


@pytest.mark.asyncio
async def test_a_page_that_is_gone_loses_its_card(component):
    await handle("fetched", a_result(card=a_card()))
    await handle("gone", a_result(cycle=1))

    row = component.previews[LINK]
    assert (row["state"], row["card"]) == ("gone", None)
    assert row["next_due_at"] == NOW + timedelta(days=1)


@pytest.mark.asyncio
async def test_a_given_up_link_loses_its_card_but_stays_known(component):
    await handle("fetched", a_result(card=a_card()))
    await handle("lost", a_result(cycle=1, failures=3))

    row = component.previews[LINK]
    assert (row["state"], row["card"], row["failures"]) == ("lost", None, 0)
    assert row["next_due_at"] == NOW + timedelta(days=1)


@pytest.mark.asyncio
async def test_an_unreachable_page_keeps_its_card_and_counts_the_failure(component):
    await handle("fetched", a_result(card=a_card()))
    await handle("unreachable", a_result(cycle=1, failures=2))

    row = component.previews[LINK]
    assert (row["card"], row["failures"], row["cycle"]) == (a_card(), 2, 1)
    assert row["state"] == "fetched"


@pytest.mark.asyncio
async def test_an_unchanged_page_keeps_its_card_and_clears_the_failures(component):
    await handle("fetched", a_result(card=a_card()))
    await handle("unreachable", a_result(cycle=1, failures=2))
    await handle("unchanged", a_result(cycle=2))

    row = component.previews[LINK]
    assert (row["card"], row["failures"], row["cycle"]) == (a_card(), 0, 2)


@pytest.mark.asyncio
async def test_a_first_failure_without_a_card_is_remembered_anyway(component):
    await handle("unreachable", a_result(failures=1))

    row = component.previews[LINK]
    assert (row["state"], row["card"], row["failures"]) == ("unreachable", None, 1)
    assert row["next_due_at"] == NOW + timedelta(hours=1)


@pytest.mark.asyncio
async def test_a_deleted_link_is_forgotten(component):
    await handle("fetched", a_result(card=a_card()))
    await handle("deleted", {})

    assert component.previews == {}


@pytest.mark.asyncio
async def test_the_projection_reads_its_own_topic(component, fake_bus):
    fake_bus.topic("link_previews").messages = [a_message("fetched", a_result(card=a_card()))]

    await previews.rebuild()

    assert component.previews[LINK]["card"] == a_card()


@pytest.mark.asyncio
async def test_an_event_the_topic_rejects_never_reaches_the_table(component, fake_bus):
    fake_bus.topic("link_previews").messages = [a_message("fetched", {"card": a_card()})]

    await previews.rebuild()

    assert component.previews == {}

