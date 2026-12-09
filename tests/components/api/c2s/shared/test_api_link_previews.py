# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock
from profed.components.api.c2s.shared.link_previews import projection
from profed.components.api.c2s.shared.link_previews import storage as module
from profed.core.readiness import NotReady


LINK = "https://news.example/a"

NOW = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)


def a_card() -> dict:
    return {"version": "1.0", "type": "link", "url": LINK, "title": "Ein Titel"}


def a_result(**extra) -> dict:
    return {"checked_at": NOW.isoformat(), "stable_since": NOW.isoformat(), **extra}


def a_message(event_type, payload, sequence_id=1):
    return (sequence_id, event_type, LINK, NOW, payload)


class FakeStorage:
    def __init__(self):
        self.cards = {}

    async def ensure_schema(self):
        return None

    async def upsert(self, link_url, card):
        self.cards[link_url] = card

    async def delete(self, link_url):
        self.cards.pop(link_url, None)


@pytest.fixture
def cards():
    backup = module._instance
    module._instance = FakeStorage()

    yield module._instance

    module._instance = backup


@pytest.fixture
def fake_conn():
    conn = MagicMock()
    conn.execute = AsyncMock()
    return conn


@pytest.fixture
def fake_pool(fake_conn, monkeypatch):
    pool = MagicMock()
    pool.acquire = MagicMock(return_value=MagicMock(__aenter__=AsyncMock(return_value=fake_conn),
                                                    __aexit__=AsyncMock(return_value=False)))
    monkeypatch.setattr(module, "init_pool", AsyncMock(return_value=pool))
    module._instance = None

    yield pool

    module._instance = None


async def a_storage(fake_pool):
    await module.init({})
    store = await module.storage()
    store.rebuild_finished()
    return store


@pytest.mark.asyncio
async def test_a_fetched_card_reaches_the_table(cards, fake_bus):
    fake_bus.topic("link_previews").messages = [a_message("fetched", a_result(card=a_card()))]

    await projection.rebuild()

    assert cards.cards == {LINK: a_card()}


@pytest.mark.asyncio
async def test_a_newer_card_replaces_the_one_before_it(cards, fake_bus):
    fake_bus.topic("link_previews").messages = [a_message("fetched", a_result(card=a_card()), 1),
                                                a_message("fetched", a_result(card={**a_card(), "title": "Neu"}), 2)]

    await projection.rebuild()

    assert cards.cards[LINK]["title"] == "Neu"


@pytest.mark.asyncio
async def test_a_tombstone_takes_the_card_away(cards, fake_bus):
    fake_bus.topic("link_previews").messages = [a_message("fetched", a_result(card=a_card()), 1),
                                                a_message("absent", a_result(), 2)]

    await projection.rebuild()

    assert cards.cards == {}


@pytest.mark.asyncio
async def test_a_page_that_is_gone_takes_the_card_away(cards, fake_bus):
    fake_bus.topic("link_previews").messages = [a_message("fetched", a_result(card=a_card()), 1),
                                                a_message("gone", a_result(), 2)]

    await projection.rebuild()

    assert cards.cards == {}


@pytest.mark.asyncio
async def test_a_link_without_anything_to_show_takes_the_card_away(cards, fake_bus):
    fake_bus.topic("link_previews").messages = [a_message("fetched", a_result(card=a_card()), 1),
                                                a_message("absent", a_result(), 2)]

    await projection.rebuild()

    assert cards.cards == {}


@pytest.mark.asyncio
async def test_a_link_nobody_posts_any_more_takes_the_card_away(cards, fake_bus):
    fake_bus.topic("link_previews").messages = [a_message("fetched", a_result(card=a_card()), 1),
                                                a_message("deleted", {}, 2)]

    await projection.rebuild()

    assert cards.cards == {}


@pytest.mark.asyncio
async def test_the_verbs_of_the_round_before_do_not_disturb_the_card(cards, fake_bus):
    fake_bus.topic("link_previews").messages = [a_message("fetched", a_result(card=a_card()), 1),
                                                a_message("unreachable", a_result(), 2),
                                                a_message("unchanged", a_result(), 3)]

    await projection.rebuild()

    assert cards.cards == {LINK: a_card()}


@pytest.mark.asyncio
async def test_the_schema_holds_one_card_per_link(fake_pool, fake_conn):
    await (await a_storage(fake_pool)).ensure_schema()

    statements = [call.args[0] for call in fake_conn.execute.await_args_list]
    assert any("api.link_previews" in s and "PRIMARY KEY (link_url)" in s for s in statements)


@pytest.mark.asyncio
async def test_a_card_is_stored_as_an_object_under_its_link(fake_pool, fake_conn):
    await (await a_storage(fake_pool)).upsert(LINK, a_card())

    sql, *args = fake_conn.execute.await_args.args
    assert "ON CONFLICT (link_url) DO UPDATE" in sql
    assert args == [LINK, a_card()]


@pytest.mark.asyncio
async def test_a_card_is_deleted_by_its_link(fake_pool, fake_conn):
    await (await a_storage(fake_pool)).delete(LINK)

    sql, *args = fake_conn.execute.await_args.args
    assert "DELETE FROM" in sql and "api.link_previews" in sql
    assert args == [LINK]


@pytest.mark.asyncio
async def test_the_storage_is_not_ready_before_it_is_initialized():
    module._instance = None

    with pytest.raises(NotReady):
        await module.storage()

