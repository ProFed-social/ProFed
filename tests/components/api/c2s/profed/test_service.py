# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest
from types import SimpleNamespace
from unittest.mock import AsyncMock

from profed.components.api.c2s.profed.timeline import service
from profed.components.api.c2s.shared.statuses import hidden


class _Status:
    def __init__(self, id):
        self.id = id


def _part(url, mastodon_id, visible=True, parent=None):
    return {"url": url,
            "mastodon_id": mastodon_id,
            "in_reply_to": parent,
            "visible": visible,
            "emitted_at": "2026-10-05T12:00:00+00:00",
            "content": {"url": url} if visible else None}


@pytest.fixture(autouse=True)
def viewer_actor_url(monkeypatch):
    monkeypatch.setattr(service, "actor_url_from_username", lambda username: f"https://x/actors/{username}")


@pytest.mark.asyncio
async def test_build_block_normal_post_has_no_booster_and_no_highlights(monkeypatch):
    part_rows = [_part("a1", 1), _part("a2", 2)]
    ao = SimpleNamespace(thread_of=AsyncMock(return_value=part_rows), boosted_parts=AsyncMock())
    monkeypatch.setattr(service.as_objects, "storage", AsyncMock(return_value=ao))
    monkeypatch.setattr(service, "make_statuses", AsyncMock(return_value=[_Status("1"), _Status("2")]))

    block = await service._build_block({"root": "a1", "booster": None, "mastodon_id": 5}, "https://x/actors/me")

    ao.thread_of.assert_awaited_once_with("a1", viewer="https://x/actors/me", hide=("direct",))
    ao.boosted_parts.assert_not_awaited()
    assert [s.id for s in block["parts"]] == ["1", "2"]
    assert block["booster"] is None
    assert block["boosted"] == set()
    assert block["cursor"] == 5


@pytest.mark.asyncio
async def test_build_block_boost_highlights_boosted_parts_and_sets_booster(monkeypatch):
    part_rows = [_part("a1", 1), _part("a2", 2), _part("a4", 4)]
    ao = SimpleNamespace(thread_of=AsyncMock(return_value=part_rows),
                         boosted_parts=AsyncMock(return_value=["a2", "a4"]))
    monkeypatch.setattr(service.as_objects, "storage", AsyncMock(return_value=ao))
    monkeypatch.setattr(service, "make_statuses",
                        AsyncMock(return_value=[_Status("1"), _Status("2"), _Status("4")]))
    monkeypatch.setattr(service, "cached_multiple", AsyncMock(return_value={"X": "acct-X"}))

    block = await service._build_block({"root": "a1", "booster": "X", "mastodon_id": 6}, "https://x/actors/me")

    ao.boosted_parts.assert_awaited_once_with("X", ["a1", "a2", "a4"])
    assert block["boosted"] == {"2", "4"}
    assert block["booster"] == "acct-X"
    assert block["cursor"] == 6


@pytest.mark.asyncio
async def test_timeline_wires_thread_roots_through_grouping(monkeypatch):
    async def rows(username):
        for row in [{"mastodon_id": 2, "root": "a1", "booster": None},
                    {"mastodon_id": 1, "root": "a1", "booster": None}]:
            yield row

    ut = SimpleNamespace(thread_roots=lambda username, hide: rows(username))
    monkeypatch.setattr(service.user_timeline, "storage", AsyncMock(return_value=ut))
    monkeypatch.setattr(service,
                        "_build_block",
                        AsyncMock(side_effect=lambda row, viewer: {"cursor": row["mastodon_id"]}))

    blocks = await service.timeline("me", max_id=None, limit=20)

    assert [block["cursor"] async for block in blocks] == [2]


@pytest.mark.asyncio
async def test_build_block_returns_none_when_the_thread_cannot_be_resolved(monkeypatch):
    ao = SimpleNamespace(thread_of=AsyncMock(return_value=[]), boosted_parts=AsyncMock())
    monkeypatch.setattr(service.as_objects, "storage", AsyncMock(return_value=ao))
    make = AsyncMock()
    monkeypatch.setattr(service, "make_statuses", make)

    assert await service._build_block({"root": None, "booster": None, "mastodon_id": 5}, "https://x/actors/me") is None
    ao.thread_of.assert_awaited_once_with(None, viewer="https://x/actors/me", hide=("direct",))
    make.assert_not_awaited()


@pytest.mark.asyncio
async def test_build_block_never_hands_a_hidden_part_to_make_statuses(monkeypatch):
    part_rows = [_part("a1", 1), _part("a2", 2, visible=False, parent="a1"), _part("a3", 3, parent="a2")]
    ao = SimpleNamespace(thread_of=AsyncMock(return_value=part_rows), boosted_parts=AsyncMock())
    monkeypatch.setattr(service.as_objects, "storage", AsyncMock(return_value=ao))
    handed = AsyncMock(return_value=[_Status("1"), _Status("2"), _Status("3")])
    monkeypatch.setattr(service, "make_statuses", handed)

    await service._build_block({"root": "a1", "booster": None, "mastodon_id": 5}, "https://x/actors/me")

    assert all(row["content"] is not None for row in handed.await_args.args[0])


@pytest.mark.asyncio
async def test_build_block_puts_a_placeholder_where_a_part_is_hidden(monkeypatch):
    part_rows = [_part("a1", 1), _part("a2", 2, visible=False, parent="a1"), _part("a3", 3, parent="a2")]
    ao = SimpleNamespace(thread_of=AsyncMock(return_value=part_rows), boosted_parts=AsyncMock())
    monkeypatch.setattr(service.as_objects, "storage", AsyncMock(return_value=ao))
    handed = AsyncMock(return_value=[_Status("1"), _Status("2"), _Status("3")])
    monkeypatch.setattr(service, "make_statuses", handed)

    await service._build_block({"root": "a1", "booster": None, "mastodon_id": 5}, "https://x/actors/me")

    rows = handed.await_args.args[0]
    assert [row["url"] for row in rows] == ["a1", "a2", "a3"]
    assert rows[1]["content"]["status"]["content"] == hidden.HIDDEN_CONTENT


@pytest.mark.asyncio
async def test_build_block_drops_a_hidden_part_without_anything_visible_below(monkeypatch):
    part_rows = [_part("a1", 1), _part("a2", 2, visible=False, parent="a1")]
    ao = SimpleNamespace(thread_of=AsyncMock(return_value=part_rows), boosted_parts=AsyncMock())
    monkeypatch.setattr(service.as_objects, "storage", AsyncMock(return_value=ao))
    handed = AsyncMock(return_value=[_Status("1")])
    monkeypatch.setattr(service, "make_statuses", handed)

    await service._build_block({"root": "a1", "booster": None, "mastodon_id": 5}, "https://x/actors/me")

    assert [row["url"] for row in handed.await_args.args[0]] == ["a1"]


@pytest.mark.asyncio
async def test_timeline_asks_for_roots_without_private_messages(monkeypatch):
    async def rows(username, hide):
        captured["hide"] = hide
        for row in []:
            yield row

    captured = {}
    ut = SimpleNamespace(thread_roots=lambda username, hide: rows(username, hide))
    monkeypatch.setattr(service.user_timeline, "storage", AsyncMock(return_value=ut))

    assert [block async for block in await service.timeline("me", max_id=None, limit=20)] == []
    assert captured["hide"] == ("direct",)

