# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest
from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch
from profed.components.delivery_splitter import translator
from profed.components.delivery_splitter import storage as storage_module


AT = datetime(2026, 4, 1, tzinfo=timezone.utc)


class FakeStorage:
    def __init__(self):
        self.recipients: dict[str, set[str]] = {}

    async def get_recipients(self, object_url):
        return set(self.recipients.get(object_url, set()))

    async def put_recipients(self, object_url, recipients):
        self.recipients[object_url] = set(recipients)

    async def drop_recipients(self, object_url):
        self.recipients.pop(object_url, None)


@pytest.fixture
def fake_storage():
    backup = storage_module._instance
    storage_module._instance = FakeStorage()
    yield storage_module._instance
    storage_module._instance = backup


PUBLIC = "https://www.w3.org/ns/activitystreams#Public"


def _payload(to=None, cc=None, tag=None):
    return {"username": "alice",
            "activity": {"actor": "https://example.com/actors/alice",
                         "object": {"id": "https://example.com/notes/1",
                                    "type": "Note",
                                    "to": [PUBLIC] if to is None else to,
                                    "cc": cc or [],
                                    "tag": tag or []}}}


@pytest.mark.asyncio
async def test_create_queues_one_delivery_per_recipient(fake_bus, fake_storage):
    recipients = {"https://r.example/bob", "https://r.example/carol"}
    with patch.object(translator, "recipients_at", AsyncMock(return_value=recipients)), \
         patch.object(translator, "actor_url_from_username", return_value="https://example.com/actors/alice"):
        await translator._create("Create", "https://example.com/act/1", _payload(), AT)

    published = fake_bus.topic("deliveries").published
    assert len(published) == 2
    assert all(p["event_type"] == "queued" for p in published)
    assert {p["object_id"] for p in published} == {
        "https://example.com/act/1|https://r.example/bob",
        "https://example.com/act/1|https://r.example/carol"}
    assert all(p["payload"]["username"] == "alice" for p in published)
    assert all(p["payload"]["activity"]["id"] == "https://example.com/act/1" for p in published)
    assert all(p["payload"]["activity"]["type"] == "Create" for p in published)


@pytest.mark.asyncio
async def test_create_queries_recipients_at_activity_time(fake_bus, fake_storage):
    with patch.object(translator, "recipients_at", AsyncMock(return_value=set())) as rec, \
         patch.object(translator, "actor_url_from_username", return_value="https://example.com/actors/alice"):
        await translator._create("Create", "https://example.com/act/1", _payload(), AT)

    rec.assert_awaited_once_with("https://example.com/actors/alice", AT)


@pytest.mark.asyncio
async def test_create_without_recipients_publishes_nothing(fake_bus, fake_storage):
    with patch.object(translator, "recipients_at", AsyncMock(return_value=set())), \
         patch.object(translator, "actor_url_from_username", return_value="https://example.com/actors/alice"):
        await translator._create("Create", "https://example.com/act/1", _payload(), AT)

    assert fake_bus.topic("deliveries").published == []


def _undo_payload(inner_type, inner_object):
    return {"username": "alice",
            "activity": {"actor": "https://example.com/actors/alice",
                         "object": {"id": "https://example.com/actors/alice#act/1",
                                    "type": inner_type,
                                    "actor": "https://example.com/actors/alice",
                                    "object": inner_object}}}


async def test_an_undone_boost_reaches_everyone_who_saw_it(fake_bus, fake_storage):
    fake_storage.recipients["https://r.example/notes/7"] = {"https://r.example/bob", "https://r.example/carol"}

    await translator._undo("Undo",
                           "https://example.com/actors/alice#undo/1",
                           _undo_payload("Announce", "https://r.example/notes/7"),
                           AT)

    published = fake_bus.topic("deliveries").published
    assert {message["object_id"].split("|")[1] for message in published} == {"https://r.example/bob",
                                                                             "https://r.example/carol"}


async def test_an_undone_boost_forgets_its_recipients(fake_bus, fake_storage):
    fake_storage.recipients["https://r.example/notes/7"] = {"https://r.example/bob"}

    await translator._undo("Undo",
                           "https://example.com/actors/alice#undo/1",
                           _undo_payload("Announce", "https://r.example/notes/7"),
                           AT)

    assert "https://r.example/notes/7" not in fake_storage.recipients


async def test_an_undone_follow_still_goes_to_its_target(fake_bus, fake_storage):
    await translator._undo("Undo",
                           "https://example.com/actors/alice#undo/1",
                           _undo_payload("Follow", "https://r.example/bob"),
                           AT)

    published = fake_bus.topic("deliveries").published
    assert {message["object_id"].split("|")[1] for message in published} == {"https://r.example/bob"}


def test_follow_target_is_object_string():
    assert translator._follow_target({"object": "https://r.example/bob"}) == "https://r.example/bob"


def test_accept_target_is_object_actor():
    assert translator._accept_target({"object": {"actor": "https://r.example/bob"}}) == "https://r.example/bob"


def test_undo_target_is_object_object():
    assert translator._undo_target({"object": {"object": "https://r.example/bob"}}) == "https://r.example/bob"


def test_follow_target_of_dict_is_none():
    assert translator._follow_target({"object": {"type": "Note"}}) is None


def test_directed_recipients_is_the_target_url():
    result = translator._directed_recipients(translator._accept_target, {"object": {"actor": "https://r.example/bob"}})

    assert result == {"https://r.example/bob"}


def test_directed_recipients_without_a_target_is_empty():
    assert translator._directed_recipients(translator._accept_target, {"object": {"type": "Note"}}) == set()


def test_mentioned_actors_are_the_hrefs():
    activity = {"object": {"tag": [{"type": "Mention", "href": "https://r.example/bob"},
                                   {"type": "Hashtag", "href": "https://r.example/tag"}]}}

    assert translator._mentioned_actors(activity) == {"https://r.example/bob"}


def test_an_activity_without_an_object_dict_mentions_nobody():
    assert translator._mentioned_actors({"object": "https://r.example/note"}) == set()


@pytest.mark.asyncio
async def test_create_recipients_uses_recipients_at():
    with patch.object(translator, "recipients_at", AsyncMock(return_value={"https://r.example/x"})), \
         patch.object(translator, "actor_url_from_username", return_value="https://example.com/actors/alice"):
        result = await translator._create_recipients("https://example.com/notes/1",
                                                     {"object": {"to": [PUBLIC]}},
                                                     "alice",
                                                     AT)
    assert result == {"https://r.example/x"}


@pytest.mark.asyncio
async def test_a_followers_only_create_still_reaches_the_followers():
    with patch.object(translator, "recipients_at", AsyncMock(return_value={"https://r.example/x"})), \
         patch.object(translator, "actor_url_from_username", return_value="https://example.com/actors/alice"):
        result = await translator._create_recipients(
                "https://example.com/notes/1",
                {"object": {"to": ["https://example.com/actors/alice/followers"]}},
                "alice",
                AT)

    assert result == {"https://r.example/x"}


@pytest.mark.asyncio
async def test_a_direct_create_does_not_reach_the_followers():
    with patch.object(translator, "recipients_at", AsyncMock(return_value={"https://r.example/x"})), \
         patch.object(translator, "actor_url_from_username", return_value="https://example.com/actors/alice"):
        result = await translator._create_recipients("https://example.com/notes/1",
                                                     {"object": {"to": ["https://r.example/bob"]}},
                                                     "alice",
                                                     AT)

    assert result == set()


@pytest.mark.asyncio
async def test_another_actors_followers_do_not_pull_in_ours():
    with patch.object(translator, "recipients_at", AsyncMock(return_value={"https://r.example/x"})), \
         patch.object(translator, "actor_url_from_username", return_value="https://example.com/actors/alice"):
        result = await translator._create_recipients(
                "https://example.com/notes/1",
                {"object": {"cc": ["https://r.example/actors/bob/followers"]}},
                "alice",
                AT)

    assert result == set()


@pytest.mark.asyncio
async def test_directed_queues_to_resolved_target(fake_bus, fake_storage):
    await translator._accept("Accept",
                             "https://x/act/1",
                             {"username": "alice", "activity": {"object": {"actor": "https://r.example/bob"}}},
                             AT)

    published = fake_bus.topic("deliveries").published
    assert len(published) == 1
    assert published[0]["object_id"] == "https://x/act/1|https://r.example/bob"
    assert published[0]["payload"]["activity"]["type"] == "Accept"


@pytest.mark.asyncio
async def test_reject_queues_to_target_from_object_actor(fake_bus, fake_storage):
    await translator._accept("Reject",
                             "https://x/act/1",
                             {"username": "alice", "activity": {"object": {"actor": "https://r.example/bob"}}},
                             AT)

    published = fake_bus.topic("deliveries").published
    assert len(published) == 1
    assert published[0]["object_id"] == "https://x/act/1|https://r.example/bob"
    assert published[0]["payload"]["activity"]["type"] == "Reject"


def _payload_with_mention(mention_url="https://remote.example/actors/dave"):
    return _payload(tag=[{"type": "Mention", "href": mention_url, "name": "@dave@remote.example"}])


@pytest.mark.asyncio
async def test_create_stores_recipients_under_the_object_url(fake_bus, fake_storage):
    with patch.object(translator, "recipients_at", AsyncMock(return_value={"bob@remote.example"})), \
         patch.object(translator, "actor_url_from_username", return_value="https://example.com/actors/alice"):
        await translator._create("Create", "https://example.com/act/1", _payload(), AT)

    assert fake_storage.recipients["https://example.com/notes/1"] == {"bob@remote.example"}


@pytest.mark.asyncio
async def test_create_includes_mentioned_accounts_as_recipients(fake_bus, fake_storage):
    with patch.object(translator, "recipients_at", AsyncMock(return_value={"https://r.example/bob"})), \
         patch.object(translator, "actor_url_from_username", return_value="https://example.com/actors/alice"):
        await translator._create("Create", "https://example.com/act/1", _payload_with_mention(), AT)

    queued = {p["object_id"].split("|", 1)[1] for p in fake_bus.topic("deliveries").published}
    assert queued == {"https://r.example/bob", "https://remote.example/actors/dave"}


@pytest.mark.asyncio
async def test_update_unions_new_recipients_with_the_stored_ones(fake_bus, fake_storage):
    fake_storage.recipients["https://example.com/notes/1"] = {"dave@remote.example"}
    with patch.object(translator, "recipients_at", AsyncMock(return_value={"bob@remote.example"})), \
         patch.object(translator, "actor_url_from_username", return_value="https://example.com/actors/alice"):
        await translator._update("Update", "https://example.com/act/2", _payload(), AT)

    assert fake_storage.recipients["https://example.com/notes/1"] == {"bob@remote.example", "dave@remote.example"}


@pytest.mark.asyncio
async def test_update_delivers_to_recipients_who_only_saw_the_create(fake_bus, fake_storage):
    fake_storage.recipients["https://example.com/notes/1"] = {"dave@remote.example"}
    with patch.object(translator, "recipients_at", AsyncMock(return_value=set())), \
         patch.object(translator, "actor_url_from_username", return_value="https://example.com/actors/alice"):
        await translator._update("Update", "https://example.com/act/2", _payload(), AT)

    queued = {p["object_id"].split("|", 1)[1] for p in fake_bus.topic("deliveries").published}
    assert "dave@remote.example" in queued


@pytest.mark.asyncio
async def test_delete_delivers_to_everyone_who_ever_received_the_object(fake_bus, fake_storage):
    fake_storage.recipients["https://example.com/notes/1"] = {"bob@remote.example", "dave@remote.example"}
    delete_payload = {"username": "alice",
                      "activity": {"actor": "https://example.com/actors/alice",
                                   "object": "https://example.com/notes/1"}}
    with patch.object(translator, "recipients_at", AsyncMock(return_value=set())), \
         patch.object(translator, "actor_url_from_username", return_value="https://example.com/actors/alice"):
        await translator._delete("Delete", "https://example.com/act/3", delete_payload, AT)

    queued = {p["object_id"].split("|", 1)[1] for p in fake_bus.topic("deliveries").published}
    assert queued == {"bob@remote.example", "dave@remote.example"}


@pytest.mark.asyncio
async def test_delete_drops_the_recipients_row(fake_bus, fake_storage):
    fake_storage.recipients["https://example.com/notes/1"] = {"bob@remote.example"}
    delete_payload = {"username": "alice",
                      "activity": {"actor": "https://example.com/actors/alice",
                                   "object": "https://example.com/notes/1"}}
    with patch.object(translator, "recipients_at", AsyncMock(return_value=set())), \
         patch.object(translator, "actor_url_from_username", return_value="https://example.com/actors/alice"):
        await translator._delete("Delete", "https://example.com/act/3", delete_payload, AT)

    assert "https://example.com/notes/1" not in fake_storage.recipients


@pytest.mark.asyncio
async def test_create_of_a_direct_note_reaches_only_the_mentioned(fake_bus, fake_storage):
    payload = _payload(to=["https://remote.example/actors/dave"],
                       tag=[{"type": "Mention",
                             "href": "https://remote.example/actors/dave",
                             "name": "@dave@remote.example"}])
    with patch.object(translator, "recipients_at", AsyncMock(return_value={"https://r.example/bob"})), \
         patch.object(translator, "actor_url_from_username", return_value="https://example.com/actors/alice"):
        await translator._create("Create", "https://example.com/act/1", payload, AT)

    queued = {p["object_id"].split("|", 1)[1] for p in fake_bus.topic("deliveries").published}
    assert queued == {"https://remote.example/actors/dave"}


@pytest.mark.asyncio
async def test_create_of_a_direct_note_does_not_query_the_followers(fake_bus, fake_storage):
    with patch.object(translator, "recipients_at", AsyncMock(return_value=set())) as rec, \
         patch.object(translator, "actor_url_from_username", return_value="https://example.com/actors/alice"):
        await translator._create("Create",
                                 "https://example.com/act/1",
                                 _payload(to=["https://remote.example/actors/dave"]),
                                 AT)

    rec.assert_not_awaited()


@pytest.mark.asyncio
async def test_create_of_an_unlisted_note_reaches_the_followers(fake_bus, fake_storage):
    with patch.object(translator, "recipients_at", AsyncMock(return_value={"bob@remote.example"})), \
         patch.object(translator, "actor_url_from_username", return_value="https://example.com/actors/alice"):
        await translator._create("Create", "https://example.com/act/1", _payload(to=[], cc=[PUBLIC]), AT)

    queued = {p["object_id"].split("|", 1)[1] for p in fake_bus.topic("deliveries").published}
    assert queued == {"bob@remote.example"}


@pytest.mark.asyncio
async def test_create_reads_the_audience_from_the_activity_as_well(fake_bus, fake_storage):
    payload = _payload(to=[])
    payload["activity"]["to"] = [PUBLIC]
    with patch.object(translator, "recipients_at", AsyncMock(return_value={"bob@remote.example"})), \
         patch.object(translator, "actor_url_from_username", return_value="https://example.com/actors/alice"):
        await translator._create("Create", "https://example.com/act/1", payload, AT)

    queued = {p["object_id"].split("|", 1)[1] for p in fake_bus.topic("deliveries").published}
    assert queued == {"bob@remote.example"}


@pytest.mark.asyncio
async def test_update_of_a_direct_note_keeps_the_stored_recipients(fake_bus, fake_storage):
    fake_storage.recipients["https://example.com/notes/1"] = {"dave@remote.example"}
    with patch.object(translator, "recipients_at", AsyncMock(return_value={"bob@remote.example"})), \
         patch.object(translator, "actor_url_from_username", return_value="https://example.com/actors/alice"):
        await translator._update("Update",
                                 "https://example.com/act/2",
                                 _payload(to=["https://remote.example/actors/dave"]),
                                 AT)

    queued = {p["object_id"].split("|", 1)[1] for p in fake_bus.topic("deliveries").published}
    assert queued == {"dave@remote.example"}


def test_audience_collects_to_and_cc_from_activity_and_object():
    activity = {"to": ["https://a/1"], "cc": ["https://a/2"], "object": {"to": ["https://o/1"], "cc": ["https://o/2"]}}

    assert translator._audience(activity) == {"https://a/1", "https://a/2", "https://o/1", "https://o/2"}


def test_audience_of_an_activity_without_addressing_is_empty():
    assert translator._audience({"object": {"id": "https://example.com/notes/1"}}) == set()


def test_audience_survives_a_string_object():
    assert translator._audience({"object": "https://example.com/notes/1"}) == set()


def _like_payload():
    return {"username": "alice",
            "activity": {"actor": "https://example.com/actors/alice",
                         "object": "https://r.example/notes/7",
                         "content": "🎉",
                         "to": ["https://r.example/bob"]}}


async def test_a_like_is_delivered_to_the_addressed_author(fake_bus, fake_storage):
    await translator._reaction("Like", "https://example.com/actors/alice#like/1", _like_payload(), AT)

    published = fake_bus.topic("deliveries").published
    assert {message["object_id"].split("|")[1] for message in published} == {"https://r.example/bob"}


async def test_an_emoji_react_is_delivered_to_the_addressed_author(fake_bus, fake_storage):
    await translator._reaction("EmojiReact", "https://example.com/actors/alice#react/1", _like_payload(), AT)

    published = fake_bus.topic("deliveries").published
    assert {message["object_id"].split("|")[1] for message in published} == {"https://r.example/bob"}
    assert published[0]["payload"]["activity"]["type"] == "EmojiReact"


async def test_an_emoji_react_is_registered_on_the_activities_topic(fake_bus, fake_storage):
    fake_bus.topic("deliverable_activities").messages.append((1,
                                                              "EmojiReact",
                                                              "https://example.com/actors/alice#react/1",
                                                              AT,
                                                              _like_payload()))

    await translator.rebuild()

    published = fake_bus.topic("deliveries").published
    assert {message["object_id"].split("|")[1] for message in published} == {"https://r.example/bob"}


async def test_an_undone_emoji_react_goes_to_the_addressed_author(fake_bus, fake_storage):
    payload = _undo_payload("EmojiReact", "https://r.example/notes/7")
    payload["activity"]["to"] = ["https://r.example/bob"]

    await translator._undo("Undo", "https://example.com/actors/alice#undo/1", payload, AT)

    published = fake_bus.topic("deliveries").published
    assert {message["object_id"].split("|")[1] for message in published} == {"https://r.example/bob"}


async def test_a_like_without_a_recipient_is_delivered_to_nobody(fake_bus, fake_storage):
    payload = _like_payload()
    payload["activity"]["to"] = []

    await translator._reaction("Like", "https://example.com/actors/alice#like/1", payload, AT)

    assert fake_bus.topic("deliveries").published == []


async def test_an_undone_like_goes_to_the_addressed_author(fake_bus, fake_storage):
    payload = _undo_payload("Like", "https://r.example/notes/7")
    payload["activity"]["to"] = ["https://r.example/bob"]

    await translator._undo("Undo", "https://example.com/actors/alice#undo/1", payload, AT)

    published = fake_bus.topic("deliveries").published
    assert {message["object_id"].split("|")[1] for message in published} == {"https://r.example/bob"}


@pytest.mark.asyncio
async def test_a_boost_reaches_the_named_actors_but_not_the_public_collection(fake_bus, fake_storage):
    payload = {"username": "alice",
               "activity": {"actor": "https://example.com/actors/alice",
                            "object": "https://r.example/notes/7",
                            "to": [PUBLIC],
                            "cc": [PUBLIC, "https://example.com/actors/alice/followers", "https://r.example/bob"]}}
    with patch.object(translator, "recipients_at", AsyncMock(return_value=set())), \
         patch.object(translator, "actor_url_from_username", return_value="https://example.com/actors/alice"):
        await translator._announce("Announce", "https://example.com/actors/alice#announce/1", payload, AT)

    published = fake_bus.topic("deliveries").published
    assert {message["object_id"].split("|")[1] for message in published} == {"https://r.example/bob"}


def test_the_sole_addressee_is_the_one_actor_in_to():
    assert translator.sole_addressee({"to": ["https://r.example/bob"]}) == "https://r.example/bob"


def test_an_unaddressed_activity_has_no_sole_addressee():
    assert translator.sole_addressee({}) is None


async def test_a_like_from_the_activities_topic_is_delivered(fake_bus, fake_storage):
    fake_bus.topic("deliverable_activities").messages = [(1,
                                                          "Like",
                                                          "https://example.com/actors/alice#like/1",
                                                          AT,
                                                          _like_payload())]

    await translator.rebuild()

    published = fake_bus.topic("deliveries").published
    assert {message["object_id"].split("|")[1] for message in published} == {"https://r.example/bob"}


def liked_for_amce() -> dict:
    return {"actor": "https://example.com/actors/amce_",
            "object": "https://r.example/notes/7",
            "to": ["https://r.example/bob"]}


async def test_the_person_behind_an_organization_is_not_delivered(fake_bus, fake_storage):
    await translator._reaction("Like",
                               "https://example.com/actors/amce_#like/1",
                               {"username": "amce_", "person": "alice", "activity": liked_for_amce()},
                               AT)

    [queued] = fake_bus.topic("deliveries").published
    assert queued["payload"] == {"username": "amce_",
                                 "activity": {"id": "https://example.com/actors/amce_#like/1",
                                              "type": "Like",
                                              **liked_for_amce()}}


def alice() -> str:
    return "https://example.com/actors/alice"


def about_alice(event_type="Update", to=(PUBLIC,), object=None):
    def whole() -> str | dict:
        return alice() if event_type == "Delete" else {"id": alice(), "type": "Person"}

    return (1,
            event_type,
            f"{alice()}#{event_type.lower()}/1",
            AT,
            {"username": "alice", "activity": {"actor": alice(), "to": list(to), "object": object or whole()}})


async def reached(fake_bus, monkeypatch, event):
    monkeypatch.setattr(translator, "recipients_at", AsyncMock(return_value={"https://r.example/follower"}))
    monkeypatch.setattr(translator, "followed_at", AsyncMock(return_value={"https://r.example/followed"}))
    fake_bus.topic("deliverable_activities").messages = [event]
    await translator.rebuild()
    return {delivery["object_id"].split("|", 1)[1] for delivery in fake_bus.topic("deliveries").published}


@pytest.mark.parametrize("event_type", ["Update", "Delete"])
async def test_what_happens_to_an_actor_reaches_followers_and_followed(fake_bus, fake_storage, monkeypatch, event_type):
    assert await reached(fake_bus, monkeypatch, about_alice(event_type)) == {"https://r.example/follower",
                                                                             "https://r.example/followed"}


async def test_followers_and_followed_are_those_at_the_time_of_the_change(fake_bus, fake_storage, monkeypatch):
    followers, followed = AsyncMock(return_value=set()), AsyncMock(return_value=set())
    monkeypatch.setattr(translator, "recipients_at", followers)
    monkeypatch.setattr(translator, "followed_at", followed)
    fake_bus.topic("deliverable_activities").messages = [about_alice()]

    await translator.rebuild()

    followers.assert_awaited_once_with(alice(), AT)
    followed.assert_awaited_once_with(alice(), AT)


async def test_the_deletion_of_an_actor_reaches_everybody_who_ever_heard_of_it(fake_bus, fake_storage, monkeypatch):
    fake_storage.recipients[alice()] = {"https://r.example/former"}

    assert "https://r.example/former" in await reached(fake_bus, monkeypatch, about_alice("Delete"))


async def test_a_changed_post_does_not_reach_the_followed(fake_bus, fake_storage, monkeypatch):
    note = {"id": "https://example.com/notes/1", "type": "Note", "to": [PUBLIC]}

    assert await reached(fake_bus, monkeypatch, about_alice(object=note)) == {"https://r.example/follower"}


async def test_a_deleted_post_reaches_only_those_who_got_it(fake_bus, fake_storage, monkeypatch):
    fake_storage.recipients["https://example.com/notes/1"] = {"https://r.example/former"}

    assert await reached(fake_bus,
                         monkeypatch,
                         about_alice("Delete", object="https://example.com/notes/1")) == {"https://r.example/former"}


async def test_old_updates_without_an_audience_are_not_sent_afterwards(fake_bus, fake_storage, monkeypatch):
    assert await reached(fake_bus, monkeypatch, about_alice(to=())) == set()

