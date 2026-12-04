# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest
from datetime import datetime, timezone
from unittest.mock import Mock, patch
from profed.components.activity_resolver import translator


EMITTED = datetime(2026, 5, 1, tzinfo=timezone.utc)


def _payload(actor="https://remote.example/users/bob", obj=None):
    return {"username": "alice",
            "activity": {"actor": actor,
                         "object": obj if obj is not None
                         else {"id": "https://remote.example/notes/1", "type": "Note"}}}


@pytest.mark.asyncio
async def test_create_flattens_and_publishes(fake_bus):
    flattened = {"actor": "https://remote.example/users/bob", "object": "https://remote.example/notes/1"}

    with patch.object(translator, "flatten_references", Mock(return_value=flattened)) as flatten:
        await translator._forwarder(True)("Create", "https://remote.example/act/1", _payload(), EMITTED, 5)

    flatten.assert_called_once()
    published = fake_bus.topic("resolved_activities").published
    assert len(published) == 1
    assert published[0]["event_type"] == "Create"
    assert published[0]["object_id"] == "https://remote.example/act/1"
    assert published[0]["payload"]["username"] == "alice"
    assert published[0]["payload"]["activity"] == flattened


@pytest.mark.asyncio
async def test_flatten_receives_the_envelope_and_the_fetcher_enqueue(fake_bus):
    with patch.object(translator, "flatten_references", Mock(return_value={})) as flatten:
        await translator._forwarder(True)("Create", "https://remote.example/act/1", _payload(), EMITTED, 5)

    _, object_id, event_type, emitted_at, _, enqueue = flatten.call_args.args
    assert object_id == "https://remote.example/act/1"
    assert event_type == "Create"
    assert emitted_at == EMITTED
    assert enqueue is translator.fetcher.enqueue


@pytest.mark.asyncio
async def test_delete_passes_through_without_flattening(fake_bus):
    payload = _payload(obj="https://remote.example/notes/1")

    with patch.object(translator, "flatten_references", Mock()) as flatten:
        await translator._forwarder(False)("Delete", "https://remote.example/act/2", payload, EMITTED, 6)

    flatten.assert_not_called()
    published = fake_bus.topic("resolved_activities").published
    assert published[0]["payload"]["activity"]["object"] == "https://remote.example/notes/1"


@pytest.mark.asyncio
async def test_message_id_is_derived_from_source_sequence(fake_bus):
    with patch.object(translator, "flatten_references", Mock(return_value={})):
        await translator._forwarder(True)("Create", "https://remote.example/act/1", _payload(), EMITTED, 42)

    topic = fake_bus.topic("resolved_activities", lookup_message_ids=True)
    assert await topic.exists(translator._SOURCE.message_id(42))


@pytest.mark.asyncio
async def test_already_resolved_source_event_is_skipped(fake_bus):
    topic = fake_bus.topic("resolved_activities", lookup_message_ids=True)
    async with topic.publish() as publish:
        await publish("Create", "x", {"username": "a", "activity": {}}, message_id=translator._SOURCE.message_id(7))
    before = len(topic.published)

    with patch.object(translator, "flatten_references", Mock()) as flatten:
        await translator._forwarder(True)("Create", "https://remote.example/act/1", _payload(), EMITTED, 7)

    flatten.assert_not_called()
    assert len(topic.published) == before


@pytest.mark.asyncio
async def test_undo_passes_through_without_flattening(fake_bus):
    payload = {"username": "alice",
               "activity": {"actor": "https://remote.example/bob",
                            "object": {"id": "https://remote.example/bob#announce/7",
                                       "type": "Announce",
                                       "actor": "https://remote.example/bob",
                                       "object": "https://remote.example/notes/1"}}}

    with patch.object(translator, "flatten_references", Mock()) as flatten:
        await translator._forwarder(False)("Undo", "https://remote.example/act/3", payload, EMITTED, 8)

    flatten.assert_not_called()
    published = fake_bus.topic("resolved_activities").published
    assert published[0]["payload"]["activity"]["object"]["type"] == "Announce"


@pytest.mark.asyncio
async def test_a_like_is_left_to_the_normalizer(fake_bus):
    payload = _payload(obj="https://remote.example/notes/1")

    with patch.object(translator, "flatten_references", Mock(return_value=payload["activity"])) as flatten:
        await translator._forwarder(True)("Like", "https://remote.example/bob#like/3", payload, EMITTED, 9)

    flatten.assert_not_called()
    assert fake_bus.topic("resolved_activities").published == []


@pytest.mark.asyncio
async def test_an_emoji_react_is_left_to_the_normalizer(fake_bus):
    payload = _payload(obj="https://remote.example/notes/1")
    payload["activity"]["content"] = "🎉"

    await translator._forwarder(True)("EmojiReact", "https://remote.example/bob#react/3", payload, EMITTED, 10)

    assert fake_bus.topic("resolved_activities").published == []


@pytest.mark.asyncio
async def test_an_undone_reaction_is_left_to_the_normalizer(fake_bus):
    payload = _payload(obj={"id": "https://remote.example/bob#like/3", "type": "Like"})

    await translator._forwarder(False)("Undo", "https://remote.example/bob#undo/1", payload, EMITTED, 11)

    assert fake_bus.topic("resolved_activities").published == []


@pytest.mark.asyncio
async def test_an_undone_boost_stays_with_the_resolver(fake_bus):
    payload = _payload(obj={"id": "https://remote.example/bob#announce/3", "type": "Announce"})

    await translator._forwarder(False)("Undo", "https://remote.example/bob#undo/2", payload, EMITTED, 12)

    assert fake_bus.topic("resolved_activities").published[0]["event_type"] == "Undo"


@pytest.mark.asyncio
async def test_an_incoming_object_gets_a_link_for_every_url_in_its_content(fake_bus):
    note = {"id": "https://remote.example/notes/1",
            "type": "Note",
            "content": 'see <a href="https://news.example/a">a</a> and <a href="https://news.example/b">b</a>'}
    payload = _payload(obj=note)

    with patch.object(translator, "flatten_references", Mock(return_value=payload["activity"])):
        await translator._forwarder(True)("Create", "https://remote.example/act/4", payload, EMITTED, 13)

    published = fake_bus.topic("resolved_activities").published
    assert published[0]["payload"]["activity"]["object"]["attachment"] == \
        [{"type": "Link", "href": "https://news.example/a"}, {"type": "Link", "href": "https://news.example/b"}]


@pytest.mark.asyncio
async def test_a_link_mastodon_already_sent_is_not_duplicated(fake_bus):
    note = {"id": "https://remote.example/notes/1",
            "type": "Note",
            "content": 'see <a href="https://news.example/a">a</a>',
            "attachment": [{"type": "Link", "href": "https://news.example/a"}]}
    payload = _payload(obj=note)

    with patch.object(translator, "flatten_references", Mock(return_value=payload["activity"])):
        await translator._forwarder(True)("Create", "https://remote.example/act/5", payload, EMITTED, 14)

    published = fake_bus.topic("resolved_activities").published
    assert published[0]["payload"]["activity"]["object"]["attachment"] == \
        [{"type": "Link", "href": "https://news.example/a"}]


@pytest.mark.asyncio
async def test_a_mention_in_an_incoming_object_is_not_taken_for_a_link(fake_bus):
    note = {"id": "https://remote.example/notes/1",
            "type": "Note",
            "content": '<a class="u-url mention" href="https://remote.example/users/bob">@bob</a> hi'}
    payload = _payload(obj=note)

    with patch.object(translator, "flatten_references", Mock(return_value=payload["activity"])):
        await translator._forwarder(True)("Create", "https://remote.example/act/6", payload, EMITTED, 15)

    published = fake_bus.topic("resolved_activities").published
    assert "attachment" not in published[0]["payload"]["activity"]["object"]


@pytest.mark.asyncio
async def test_a_delete_keeps_its_referenced_object_untouched(fake_bus):
    payload = _payload(obj="https://remote.example/notes/1")

    await translator._forwarder(False)("Delete", "https://remote.example/act/7", payload, EMITTED, 16)

    published = fake_bus.topic("resolved_activities").published
    assert published[0]["payload"]["activity"]["object"] == "https://remote.example/notes/1"

