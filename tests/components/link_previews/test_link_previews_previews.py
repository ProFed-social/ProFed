# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest
from datetime import datetime, timedelta, timezone
from profed.components.link_previews import previews
from profed.topics.link_previews_topic import check_states


LINK = "https://news.example/a"

NOW = datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc)


def a_card() -> dict:
    return {"version": "1.0", "type": "link", "title": "Ein Titel"}


def a_result(**extra) -> dict:
    return {"checked_at": NOW.isoformat(), "stable_since": NOW.isoformat(), **extra}


def a_message(event_type, payload, sequence_id=1):
    return (sequence_id, event_type, LINK, NOW, payload)


async def handle(event_type, payload):
    await previews.handlers()[event_type](LINK, payload)


@pytest.mark.asyncio
async def test_a_fetched_card_is_stored_with_what_it_was_read_with(component):
    await handle("fetched", a_result(card=a_card(), etag='"a"', content_hash="h"))

    row = component.previews[LINK]
    assert (row["state"], row["card"], row["etag"], row["content_hash"]) == ("fetched", a_card(), '"a"', "h")
    assert (row["checked_at"], row["stable_since"]) == (NOW, NOW)


@pytest.mark.asyncio
async def test_a_page_that_has_not_changed_for_long_keeps_the_time_it_last_changed(component):
    await handle("fetched", a_result(card=a_card(), stable_since=(NOW - timedelta(days=90)).isoformat()))

    assert component.previews[LINK]["stable_since"] == NOW - timedelta(days=90)


@pytest.mark.asyncio
async def test_a_tombstone_carries_no_card(component):
    await handle("absent", a_result())

    row = component.previews[LINK]
    assert (row["state"], row["card"]) == ("absent", None)


@pytest.mark.asyncio
async def test_a_page_that_is_gone_loses_its_card(component):
    await handle("fetched", a_result(card=a_card()))
    await handle("gone", a_result())

    row = component.previews[LINK]
    assert (row["state"], row["card"]) == ("gone", None)


@pytest.mark.asyncio
async def test_the_table_carries_no_schedule_of_its_own(component):
    await handle("fetched", a_result(card=a_card()))

    assert set(component.previews[LINK]) == {"link_url",
                                             "state",
                                             "card",
                                             "checked_at",
                                             "stable_since",
                                             "last_modified",
                                             "etag",
                                             "content_hash"}


@pytest.mark.asyncio
async def test_every_result_of_a_look_has_a_handler(component):
    assert set(previews.handlers()) == check_states() | {"deleted"}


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

