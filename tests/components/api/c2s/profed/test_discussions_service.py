# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest
from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Optional
from unittest.mock import AsyncMock

from profed.components.api.c2s.profed.discussions import service
from profed.components.api.c2s.shared.statuses import hidden


NOW = datetime(2026, 12, 11, 12, 0, tzinfo=timezone.utc)


class _Status:
    def __init__(self, id):
        self.id = id


def _node(url, mastodon_id, parent=None, visible=True):
    return {"url": url,
            "mastodon_id": mastodon_id,
            "in_reply_to": parent,
            "visible": visible,
            "emitted_at": NOW,
            "content": {"url": url} if visible else None}


def _store(tree, root: Optional[str] = "root"):
    return SimpleNamespace(discussion_root_of=AsyncMock(return_value=root), descendants_of=AsyncMock(return_value=tree))


def _wired(monkeypatch, store):
    monkeypatch.setattr(service.as_objects, "storage", AsyncMock(return_value=store))
    monkeypatch.setattr(service,
                        "make_statuses",
                        AsyncMock(side_effect=lambda rows, viewer: [_Status(row["url"]) for row in rows]))


def test_the_parent_map_covers_the_shown_rows_and_the_placeholders():
    shown = [{"url": "a", "in_reply_to": None}, {"url": "b", "in_reply_to": "a"}]
    placeholders = [{"url": "h", "in_reply_to": "a"}]

    assert service.parent_of(shown, placeholders) == {"a": None, "b": "a", "h": "a"}


def test_a_row_whose_parent_is_not_in_the_tree_becomes_a_top_level_node():
    rows = [_node("a", 1, parent="gone"), _node("b", 2, parent="a")]

    grouped = service.children_of(rows, {"a": "gone", "b": "a"})

    assert [row["url"] for row in grouped[None]] == ["a"]
    assert [row["url"] for row in grouped["a"]] == ["b"]


def test_the_children_keep_the_order_they_came_in():
    rows = [_node("a", 1), _node("early", 2, parent="a"), _node("late", 3, parent="a")]

    grouped = service.children_of(rows, {"a": None, "early": "a", "late": "a"})

    assert [row["url"] for row in grouped["a"]] == ["early", "late"]


def test_the_nodes_nest_the_replies():
    rows = [_node("a", 1), _node("b", 2, parent="a"), _node("c", 3, parent="b")]
    grouped = service.children_of(rows, {"a": None, "b": "a", "c": "b"})

    nodes = service.nodes_below(grouped, None, {row["url"]: _Status(row["url"]) for row in rows})

    assert [node["status"].id for node in nodes] == ["a"]
    assert [node["status"].id for node in nodes[0]["replies"]] == ["b"]
    assert [node["status"].id for node in nodes[0]["replies"][0]["replies"]] == ["c"]


@pytest.mark.asyncio
async def test_the_discussion_starts_at_the_root_of_the_given_post(monkeypatch):
    store = _store([_node("root", 1)])
    _wired(monkeypatch, store)

    await service.discussion("https://r/reply", "https://x/actors/me")

    store.discussion_root_of.assert_awaited_once_with("https://r/reply", 20)
    store.descendants_of.assert_awaited_once_with("root", 20, False, viewer="https://x/actors/me", hide=("direct",))


@pytest.mark.asyncio
async def test_the_discussion_comes_back_as_one_nested_tree(monkeypatch):
    tree = [_node("root", 1), _node("reply", 2, parent="root"), _node("deeper", 3, parent="reply")]
    _wired(monkeypatch, _store(tree))

    nodes = await service.discussion("https://r/root", "https://x/actors/me")

    assert [node["status"].id for node in nodes] == ["root"]
    assert [node["status"].id for node in nodes[0]["replies"]] == ["reply"]
    assert [node["status"].id for node in nodes[0]["replies"][0]["replies"]] == ["deeper"]


@pytest.mark.asyncio
async def test_the_replies_of_one_post_come_oldest_first(monkeypatch):
    tree = [_node("root", 1), _node("later", 9, parent="root"), _node("earlier", 4, parent="root")]
    _wired(monkeypatch, _store(tree))

    nodes = await service.discussion("https://r/root", "https://x/actors/me")

    assert [node["status"].id for node in nodes[0]["replies"]] == ["earlier", "later"]


@pytest.mark.asyncio
async def test_a_hidden_branch_becomes_a_placeholder_in_its_place(monkeypatch):
    tree = [_node("root", 1), _node("secret", 2, parent="root", visible=False), _node("answer", 3, parent="secret")]
    _wired(monkeypatch, _store(tree))

    nodes = await service.discussion("https://r/root", "https://x/actors/me")

    placeholder = nodes[0]["replies"][0]
    assert placeholder["status"].id == "secret"
    assert [node["status"].id for node in placeholder["replies"]] == ["answer"]


@pytest.mark.asyncio
async def test_the_placeholder_carries_the_hidden_marker(monkeypatch):
    tree = [_node("root", 1), _node("secret", 2, parent="root", visible=False), _node("answer", 3, parent="secret")]
    store = _store(tree)
    monkeypatch.setattr(service.as_objects, "storage", AsyncMock(return_value=store))
    handed = AsyncMock(side_effect=lambda rows, viewer: [_Status(row["url"]) for row in rows])
    monkeypatch.setattr(service, "make_statuses", handed)

    await service.discussion("https://r/root", "https://x/actors/me")

    assert handed.await_args is not None
    rows = {row["url"]: row for row in handed.await_args.args[0]}
    assert rows["secret"]["content"]["status"]["content"] == hidden.HIDDEN_CONTENT


@pytest.mark.asyncio
async def test_a_discussion_nobody_may_see_is_empty(monkeypatch):
    _wired(monkeypatch, _store([_node("root", 1, visible=False)]))

    assert await service.discussion("https://r/root", "https://x/actors/me") == []


@pytest.mark.asyncio
async def test_a_post_without_a_known_root_is_not_looked_up_any_further(monkeypatch):
    store = _store([], root=None)
    monkeypatch.setattr(service.as_objects, "storage", AsyncMock(return_value=store))
    handed = AsyncMock(return_value=[])
    monkeypatch.setattr(service, "make_statuses", handed)

    assert await service.discussion("https://r/gone", "https://x/actors/me") == []
    store.descendants_of.assert_not_awaited()
    handed.assert_not_awaited()

