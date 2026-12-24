# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest
from datetime import datetime, timedelta, timezone
from typing import Optional
from types import SimpleNamespace
from unittest.mock import AsyncMock

from profed.components.api.c2s.profed.timeline import service
from profed.components.api.c2s.shared.statuses import hidden


NOW = datetime(2026, 10, 5, 12, 0, tzinfo=timezone.utc)


def _trigger(discussion: Optional[str] = "a1", mastodon_id=5):
    return {"discussion": discussion, "mastodon_id": mastodon_id}


class _Status:
    def __init__(self, status_id):
        self.id = status_id


def _part(url, mastodon_id, visible=True, parent=None, emitted_at: Optional[datetime] = NOW):
    return {"url": url,
            "mastodon_id": mastodon_id,
            "in_reply_to": parent,
            "visible": visible,
            "emitted_at": emitted_at,
            "content": {"url": url} if visible else None}


@pytest.fixture(autouse=True)
def viewer_actor_url(monkeypatch):
    monkeypatch.setattr(service, "actor_url_from_username", lambda username: f"https://x/actors/{username}")


@pytest.fixture(autouse=True)
def discussion_settings():
    service.cfg["discussion_changes"] = 3
    service.cfg["discussion_window_hours"] = 24.0
    yield service.cfg
    service.cfg.clear()


@pytest.mark.asyncio
async def test_build_block_carries_the_parts_and_the_trigger_as_cursor(monkeypatch):
    part_rows = [_part("a1", 1), _part("a2", 2)]
    ao = SimpleNamespace(thread_of=AsyncMock(return_value=part_rows),
                         descendants_of=AsyncMock(return_value=[]),
                         boosts_in=AsyncMock(return_value=[]))
    monkeypatch.setattr(service.as_objects, "storage", AsyncMock(return_value=ao))
    monkeypatch.setattr(service, "make_statuses", AsyncMock(return_value=[_Status("1"), _Status("2")]))

    block = await service._build_block(_trigger(), "https://x/actors/me")

    assert block is not None
    ao.thread_of.assert_awaited_once_with("a1", viewer="https://x/actors/me", hide=("direct",))
    assert [s.id for s in block["parts"]] == ["1", "2"]
    assert block["cursor"] == 5


@pytest.mark.asyncio
async def test_a_boost_is_no_dimension_of_the_block_any_more(monkeypatch):
    part_rows = [_part("a1", 1)]
    ao = SimpleNamespace(thread_of=AsyncMock(return_value=part_rows),
                         descendants_of=AsyncMock(return_value=[]),
                         boosts_in=AsyncMock(return_value=[]))
    monkeypatch.setattr(service.as_objects, "storage", AsyncMock(return_value=ao))
    monkeypatch.setattr(service, "make_statuses", AsyncMock(return_value=[_Status("1")]))

    block = await service._build_block(_trigger(), "https://x/actors/me")

    assert block is not None
    assert set(block) == {"parts", "changes", "more", "cursor"}


@pytest.mark.asyncio
async def test_timeline_wires_the_roots_through_grouping(monkeypatch):
    async def rows(username, viewer):
        captured.append((username, viewer))
        for row in [_trigger(mastodon_id=2), _trigger(mastodon_id=1)]:
            yield row

    captured = []
    ut = SimpleNamespace(roots=lambda username, viewer, hide: rows(username, viewer))
    monkeypatch.setattr(service.user_timeline, "storage", AsyncMock(return_value=ut))
    monkeypatch.setattr(service,
                        "_build_block",
                        AsyncMock(side_effect=lambda row, viewer: {"cursor": row["mastodon_id"], "viewer": viewer}))

    blocks = await service.timeline("me", max_id=None, limit=20)

    assert [block async for block in blocks] == [{"cursor": 2, "viewer": "https://x/actors/me"}]
    assert captured == [("me", "https://x/actors/me")]


@pytest.mark.asyncio
async def test_build_block_returns_none_when_the_thread_cannot_be_resolved(monkeypatch):
    ao = SimpleNamespace(thread_of=AsyncMock(return_value=[]), boosts_in=AsyncMock(return_value=[]))
    monkeypatch.setattr(service.as_objects, "storage", AsyncMock(return_value=ao))
    make = AsyncMock()
    monkeypatch.setattr(service, "make_statuses", make)

    assert await service._build_block(_trigger(discussion=None), "https://x/actors/me") is None
    ao.thread_of.assert_awaited_once_with(None, viewer="https://x/actors/me", hide=("direct",))
    make.assert_not_awaited()


@pytest.mark.asyncio
async def test_build_block_never_hands_a_hidden_part_to_make_statuses(monkeypatch):
    part_rows = [_part("a1", 1), _part("a2", 2, visible=False, parent="a1"), _part("a3", 3, parent="a2")]
    ao = SimpleNamespace(thread_of=AsyncMock(return_value=part_rows),
                         descendants_of=AsyncMock(return_value=[]),
                         boosts_in=AsyncMock(return_value=[]))
    monkeypatch.setattr(service.as_objects, "storage", AsyncMock(return_value=ao))
    handed = AsyncMock(return_value=[_Status("1"), _Status("2"), _Status("3")])
    monkeypatch.setattr(service, "make_statuses", handed)

    await service._build_block(_trigger(), "https://x/actors/me")

    assert handed.await_args is not None
    assert all(row["content"] is not None for row in handed.await_args.args[0])


@pytest.mark.asyncio
async def test_build_block_puts_a_placeholder_where_a_part_is_hidden(monkeypatch):
    part_rows = [_part("a1", 1), _part("a2", 2, visible=False, parent="a1"), _part("a3", 3, parent="a2")]
    ao = SimpleNamespace(thread_of=AsyncMock(return_value=part_rows),
                         descendants_of=AsyncMock(return_value=[]),
                         boosts_in=AsyncMock(return_value=[]))
    monkeypatch.setattr(service.as_objects, "storage", AsyncMock(return_value=ao))
    handed = AsyncMock(return_value=[_Status("1"), _Status("2"), _Status("3")])
    monkeypatch.setattr(service, "make_statuses", handed)

    await service._build_block(_trigger(), "https://x/actors/me")

    assert handed.await_args is not None
    rows = handed.await_args.args[0]
    assert [row["url"] for row in rows] == ["a1", "a2", "a3"]
    assert rows[1]["content"]["status"]["content"] == hidden.HIDDEN_CONTENT


@pytest.mark.asyncio
async def test_build_block_drops_a_hidden_part_without_anything_visible_below(monkeypatch):
    part_rows = [_part("a1", 1), _part("a2", 2, visible=False, parent="a1")]
    ao = SimpleNamespace(thread_of=AsyncMock(return_value=part_rows),
                         descendants_of=AsyncMock(return_value=[]),
                         boosts_in=AsyncMock(return_value=[]))
    monkeypatch.setattr(service.as_objects, "storage", AsyncMock(return_value=ao))
    handed = AsyncMock(return_value=[_Status("1")])
    monkeypatch.setattr(service, "make_statuses", handed)

    await service._build_block(_trigger(), "https://x/actors/me")

    assert handed.await_args is not None
    assert [row["url"] for row in handed.await_args.args[0]] == ["a1"]


@pytest.mark.asyncio
async def test_timeline_asks_for_roots_without_private_messages(monkeypatch):
    async def rows(username, hide):
        captured["hide"] = hide
        for row in []:
            yield row

    captured = {}
    ut = SimpleNamespace(roots=lambda username, viewer, hide: rows(username, hide))
    monkeypatch.setattr(service.user_timeline, "storage", AsyncMock(return_value=ut))

    assert [block async for block in await service.timeline("me", max_id=None, limit=20)] == []
    assert captured["hide"] == ("direct",)


def _node(url, mastodon_id, visible=True, hours=0):
    return _part(url, mastodon_id, visible=visible, emitted_at=NOW - timedelta(hours=hours))


def _undated(url, mastodon_id):
    return _part(url, mastodon_id, emitted_at=None)


def test_the_newest_change_sets_the_window():
    assert service.newest_of([_node("a", 1, hours=5), _node("b", 2, hours=1)]) == NOW - timedelta(hours=1)


def test_a_change_nobody_may_see_does_not_set_the_window():
    assert service.newest_of([_node("a", 1, hours=5), _node("b", 2, visible=False, hours=1)]) == \
        NOW - timedelta(hours=5)


def test_a_tree_without_anything_visible_has_no_window():
    assert service.newest_of([_node("a", 1, visible=False)]) is None


def test_a_node_without_a_timestamp_does_not_set_the_window():
    assert service.newest_of([_undated("old", 1), _node("b", 2, hours=3)]) == NOW - timedelta(hours=3)


def test_a_tree_of_nodes_without_timestamps_has_no_window():
    assert service.newest_of([_undated("one", 1), _undated("two", 2)]) is None


def test_a_node_without_a_timestamp_is_no_change():
    rows = [_undated("old", 3), _node("fresh", 2)]

    assert [row["url"] for row in service.recent(rows, set(), NOW, timedelta(hours=24))] == ["fresh"]


def test_the_changes_come_newest_first():
    tree = [_node("a", 1), _node("b", 3), _node("c", 2)]

    assert [row["url"] for row in service.recent(tree, set(), NOW, timedelta(hours=24))] == ["b", "c", "a"]


def test_what_is_shown_as_the_main_post_is_no_change():
    tree = [_node("root", 1), _node("part", 2), _node("reply", 3)]

    assert [row["url"] for row in service.recent(tree, {"root", "part"}, NOW, timedelta(hours=24))] == ["reply"]


def test_a_change_nobody_may_see_is_left_out():
    tree = [_node("a", 1), _node("b", 2, visible=False)]

    assert [row["url"] for row in service.recent(tree, set(), NOW, timedelta(hours=24))] == ["a"]


def test_all_new_changes_come_newest_first():
    tree = [_node(f"r{n}", n) for n in range(1, 7)]

    kept = [row["url"] for row in service.recent(tree, set(), NOW, timedelta(hours=24))]

    assert kept == ["r6", "r5", "r4", "r3", "r2", "r1"]


def test_a_change_older_than_the_window_is_left_out():
    tree = [_node("fresh", 3, hours=1), _node("stale", 2, hours=30)]

    assert [row["url"] for row in service.recent(tree, set(), NOW, timedelta(hours=24))] == ["fresh"]


def test_the_window_counts_from_the_newest_change_not_from_now():
    tree = [_node("newest", 3, hours=100), _node("just_before", 2, hours=110)]
    newest = service.newest_of(tree)

    kept = [row["url"] for row in service.recent(tree, set(), newest, timedelta(hours=24))]

    assert kept == ["newest", "just_before"]


@pytest.mark.asyncio
async def test_a_block_carries_the_latest_changes_of_its_discussion(monkeypatch):
    part_rows = [_part("a1", 1)]
    tree = [_part("a1", 1), _node("reply", 4), _node("other", 3)]
    ao = SimpleNamespace(thread_of=AsyncMock(return_value=part_rows),
                         descendants_of=AsyncMock(return_value=tree),
                         boosts_in=AsyncMock(return_value=[]))
    monkeypatch.setattr(service.as_objects, "storage", AsyncMock(return_value=ao))
    statuses = AsyncMock(side_effect=[[_Status("1")], [_Status("4"), _Status("3")]])
    monkeypatch.setattr(service, "make_statuses", statuses)

    block = await service._build_block(_trigger(), "https://x/actors/me")

    assert block is not None
    ao.descendants_of.assert_awaited_once_with("a1",
                                               20,
                                               viewer="https://x/actors/me",
                                               hide=("direct",),
                                               break_on_author=False)
    assert [status.id for status in block["changes"]] == ["4", "3"]


@pytest.mark.asyncio
async def test_a_discussion_without_changes_carries_none(monkeypatch):
    part_rows = [_part("a1", 1)]
    ao = SimpleNamespace(thread_of=AsyncMock(return_value=part_rows),
                         descendants_of=AsyncMock(return_value=[_part("a1", 1)]),
                         boosts_in=AsyncMock(return_value=[]))
    statuses = AsyncMock(return_value=[_Status("1")])
    monkeypatch.setattr(service.as_objects, "storage", AsyncMock(return_value=ao))
    monkeypatch.setattr(service, "make_statuses", statuses)

    block = await service._build_block(_trigger(), "https://x/actors/me")

    assert block is not None
    assert block["changes"] == []
    assert statuses.await_count == 1


def _boost(url, mastodon_id, visible=True, hours=0):
    return {"url": url,
            "mastodon_id": mastodon_id,
            "visible": visible,
            "emitted_at": NOW - timedelta(hours=hours),
            "kind": "announce",
            "actor_url": "https://x/actors/booster",
            "content": {"url": "a1"} if visible else None}


@pytest.mark.asyncio
async def test_a_boost_in_the_tree_is_one_of_the_changes(monkeypatch):
    part_rows = [_part("a1", 1)]
    ao = SimpleNamespace(thread_of=AsyncMock(return_value=part_rows),
                         descendants_of=AsyncMock(return_value=[_part("a1", 1), _node("reply", 3)]),
                         boosts_in=AsyncMock(return_value=[_boost("ann", 4)]))
    monkeypatch.setattr(service.as_objects, "storage", AsyncMock(return_value=ao))
    handed = AsyncMock(side_effect=[[_Status("1")], [_Status("4"), _Status("3")]])
    monkeypatch.setattr(service, "make_statuses", handed)

    block = await service._build_block(_trigger(), "https://x/actors/me")

    assert block is not None
    ao.boosts_in.assert_awaited_once_with(["a1", "reply"], viewer="https://x/actors/me", hide=("direct",))
    assert handed.await_args is not None
    assert [row["url"] for row in handed.await_args.args[0]] == ["ann", "reply"]


@pytest.mark.asyncio
async def test_a_boost_of_what_the_block_shows_stays_a_change(monkeypatch):
    part_rows = [_part("a1", 1)]
    ao = SimpleNamespace(thread_of=AsyncMock(return_value=part_rows),
                         descendants_of=AsyncMock(return_value=[_part("a1", 1)]),
                         boosts_in=AsyncMock(return_value=[_boost("ann", 4)]))
    monkeypatch.setattr(service.as_objects, "storage", AsyncMock(return_value=ao))
    handed = AsyncMock(side_effect=[[_Status("1")], [_Status("4")]])
    monkeypatch.setattr(service, "make_statuses", handed)

    block = await service._build_block(_trigger(), "https://x/actors/me")

    assert block is not None
    assert [status.id for status in block["changes"]] == ["4"]


@pytest.mark.asyncio
async def test_a_boost_may_be_the_newest_activity_of_the_discussion(monkeypatch):
    part_rows = [_part("a1", 1)]
    tree = [_part("a1", 1, emitted_at=NOW - timedelta(hours=100)), _node("old_reply", 2, hours=100)]
    ao = SimpleNamespace(thread_of=AsyncMock(return_value=part_rows),
                         descendants_of=AsyncMock(return_value=tree),
                         boosts_in=AsyncMock(return_value=[_boost("ann", 4, hours=1)]))
    monkeypatch.setattr(service.as_objects, "storage", AsyncMock(return_value=ao))
    handed = AsyncMock(side_effect=[[_Status("1")], [_Status("4")]])
    monkeypatch.setattr(service, "make_statuses", handed)

    block = await service._build_block(_trigger(), "https://x/actors/me")

    assert block is not None
    assert handed.await_args is not None
    assert [row["url"] for row in handed.await_args.args[0]] == ["ann"]


@pytest.mark.asyncio
async def test_nothing_visible_in_the_tree_asks_for_no_boosts(monkeypatch):
    part_rows = [_part("a1", 1)]
    ao = SimpleNamespace(thread_of=AsyncMock(return_value=part_rows),
                         descendants_of=AsyncMock(return_value=[_part("hidden", 2, visible=False)]),
                         boosts_in=AsyncMock(return_value=[]))
    monkeypatch.setattr(service.as_objects, "storage", AsyncMock(return_value=ao))
    monkeypatch.setattr(service, "make_statuses", AsyncMock(return_value=[_Status("1")]))

    block = await service._build_block(_trigger(), "https://x/actors/me")

    assert block is not None
    assert block["changes"] == []
    ao.boosts_in.assert_not_awaited()


@pytest.mark.asyncio
async def test_a_boost_nobody_may_see_is_no_change(monkeypatch):
    part_rows = [_part("a1", 1)]
    ao = SimpleNamespace(thread_of=AsyncMock(return_value=part_rows),
                         descendants_of=AsyncMock(return_value=[_part("a1", 1)]),
                         boosts_in=AsyncMock(return_value=[_boost("ann", 4, visible=False)]))
    statuses = AsyncMock(return_value=[_Status("1")])
    monkeypatch.setattr(service.as_objects, "storage", AsyncMock(return_value=ao))
    monkeypatch.setattr(service, "make_statuses", statuses)

    block = await service._build_block(_trigger(), "https://x/actors/me")

    assert block is not None
    assert block["changes"] == []
    assert statuses.await_count == 1


@pytest.mark.asyncio
async def test_a_discussion_of_undated_nodes_still_builds_a_block(monkeypatch):
    part_rows = [_part("a1", 1, emitted_at=None)]
    tree = [_part("a1", 1, emitted_at=None), _part("reply", 2, emitted_at=None)]
    ao = SimpleNamespace(thread_of=AsyncMock(return_value=part_rows),
                         descendants_of=AsyncMock(return_value=tree),
                         boosts_in=AsyncMock(return_value=[]))
    monkeypatch.setattr(service.as_objects, "storage", AsyncMock(return_value=ao))
    monkeypatch.setattr(service, "make_statuses", AsyncMock(return_value=[_Status("1")]))

    block = await service._build_block(_trigger(), "https://x/actors/me")

    assert block is not None
    assert block["changes"] == []


def _six_replies_store():
    tree = [_part("a1", 1)] + [_node(f"r{n}", n) for n in range(2, 8)]
    return SimpleNamespace(thread_of=AsyncMock(return_value=[_part("a1", 1)]),
                           descendants_of=AsyncMock(return_value=tree),
                           boosts_in=AsyncMock(return_value=[]))


@pytest.mark.asyncio
async def test_a_block_shows_the_latest_three_and_counts_the_rest(monkeypatch):
    monkeypatch.setattr(service.as_objects, "storage", AsyncMock(return_value=_six_replies_store()))
    handed = AsyncMock(side_effect=lambda rows, viewer: [_Status(row["url"]) for row in rows])
    monkeypatch.setattr(service, "make_statuses", handed)

    block = await service._build_block(_trigger(), "https://x/actors/me")

    assert block is not None
    assert [status.id for status in block["changes"]] == ["r7", "r6", "r5"]
    assert block["more"] == 3


@pytest.mark.asyncio
async def test_the_number_of_shown_changes_follows_the_configuration(monkeypatch, discussion_settings):
    discussion_settings["discussion_changes"] = 2
    monkeypatch.setattr(service.as_objects, "storage", AsyncMock(return_value=_six_replies_store()))
    monkeypatch.setattr(service,
                        "make_statuses",
                        AsyncMock(side_effect=lambda rows, viewer: [_Status(row["url"]) for row in rows]))

    block = await service._build_block(_trigger(), "https://x/actors/me")

    assert block is not None
    assert [status.id for status in block["changes"]] == ["r7", "r6"]
    assert block["more"] == 4


@pytest.mark.asyncio
async def test_a_quiet_discussion_has_nothing_more(monkeypatch):
    part_rows = [_part("a1", 1)]
    ao = SimpleNamespace(thread_of=AsyncMock(return_value=part_rows),
                         descendants_of=AsyncMock(return_value=[_part("a1", 1), _node("reply", 2)]),
                         boosts_in=AsyncMock(return_value=[]))
    monkeypatch.setattr(service.as_objects, "storage", AsyncMock(return_value=ao))
    monkeypatch.setattr(service, "make_statuses", AsyncMock(side_effect=[[_Status("1")], [_Status("2")]]))

    block = await service._build_block(_trigger(), "https://x/actors/me")

    assert block is not None
    assert block["more"] == 0


@pytest.mark.asyncio
async def test_old_changes_outside_the_window_are_not_counted_as_more(monkeypatch):
    tree = [_part("a1", 1)] + [_node(f"r{n}", n) for n in range(2, 6)] + [_node("old", 1, hours=50)]
    ao = SimpleNamespace(thread_of=AsyncMock(return_value=[_part("a1", 1)]),
                         descendants_of=AsyncMock(return_value=tree),
                         boosts_in=AsyncMock(return_value=[]))
    monkeypatch.setattr(service.as_objects, "storage", AsyncMock(return_value=ao))
    monkeypatch.setattr(service,
                        "make_statuses",
                        AsyncMock(side_effect=lambda rows, viewer: [_Status(row["url"]) for row in rows]))

    block = await service._build_block(_trigger(), "https://x/actors/me")

    assert block is not None
    assert block["more"] == 1

