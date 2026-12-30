# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime, timezone
from unittest.mock import AsyncMock

import pytest

from profed.components.api.c2s.shared.statuses import as_objects, projection, user_timeline
from profed.identity import status_id


NOTE_ID = "https://remote/notes/1"

ACTOR_URL = "https://remote/bob"

LOCAL_ACTOR = "https://example.com/actors/alice"

STATUS = {"id": status_id(datetime(2026, 1, 1, tzinfo=timezone.utc), 7, own=False),
          "created_at": "2026-01-01T00:00:00.000Z",
          "uri": "https://remote/activities/1",
          "url": NOTE_ID,
          "content": "<p>hi</p>",
          "mentions": [],
          "tags": []}


def arrived():
    return datetime(2026, 7, 1, tzinfo=timezone.utc)


class RecordingStorage:
    def __init__(self):
        self.calls: list[tuple] = []
        self.audience: list[dict] = []

    async def ensure_schema(self) -> None:
        self.calls.append(("ensure_schema", ()))

    async def upsert(self, *a, **kw):
        self.calls.append(("upsert", a))
        self.audience.append(kw)

    async def update_content(self, *a):
        self.calls.append(("update_content", a))

    async def replace_links(self, *a):
        self.calls.append(("replace_links", a))

    async def delete(self, *a):
        self.calls.append(("delete", a))

    async def add(self, *a):
        self.calls.append(("add", a))

    async def remove_object(self, *a):
        self.calls.append(("remove_object", a))


@pytest.fixture
def fake_objects():
    backup = as_objects._instance
    as_objects._instance = RecordingStorage()
    yield as_objects._instance
    as_objects._instance = backup


@pytest.fixture
def fake_memberships():
    backup = user_timeline._instance
    user_timeline._instance = RecordingStorage()
    yield user_timeline._instance
    user_timeline._instance = backup


def _payload(status=STATUS, username="alice", actor_url=ACTOR_URL, reference=None, status_id=NOTE_ID):
    return {"username": username,
            "status_id": status_id,
            "actor_url": actor_url,
            "reference": reference,
            "status": status}


@pytest.mark.asyncio
async def test_create_upserts_the_content_object_and_adds_the_membership(fake_objects, fake_memberships):
    await projection._on_store("https://remote/activities/1", _payload(), arrived())

    assert ("upsert", (STATUS["id"], NOTE_ID, ACTOR_URL, STATUS, "content", None, None)) in fake_objects.calls
    assert ("add", ("alice", NOTE_ID, False)) in fake_memberships.calls


@pytest.mark.asyncio
async def test_announce_upserts_a_boost_pointing_at_its_target(fake_objects, fake_memberships):
    announce = "https://remote/bob#announce/1"
    reference = {"kind": "announce", "url": NOTE_ID}

    await projection._on_store(announce, _payload(reference=reference, status_id=announce), arrived())

    assert ("upsert", (STATUS["id"], announce, ACTOR_URL, STATUS, "announce", NOTE_ID, None)) in fake_objects.calls
    assert ("add", ("alice", announce, False)) in fake_memberships.calls


@pytest.mark.asyncio
async def test_a_reply_reference_is_not_a_reblog(fake_objects, fake_memberships):
    reference = {"kind": "reply", "url": "https://remote/notes/0"}

    await projection._on_store("https://remote/activities/1", _payload(reference=reference), arrived())

    assert ("upsert", (STATUS["id"], NOTE_ID, ACTOR_URL, STATUS, "content", None, None)) in fake_objects.calls


@pytest.mark.asyncio
async def test_update_upserts_then_updates_content_and_leaves_membership_alone(fake_objects, fake_memberships):
    edited = {**STATUS, "content": "<p>edited</p>", "edited_at": "2026-02-02T00:00:00.000Z"}

    await projection._on_update("https://remote/activities/2", _payload(status=edited), arrived())

    assert ("upsert", (STATUS["id"], NOTE_ID, ACTOR_URL, edited, "content", None, None)) in fake_objects.calls
    assert ("update_content", (NOTE_ID, edited, "2026-02-02T00:00:00.000Z")) in fake_objects.calls
    assert all(call[0] != "add" for call in fake_memberships.calls)


@pytest.mark.asyncio
async def test_delete_removes_the_object_and_every_membership(fake_objects, fake_memberships):
    await projection._on_delete("https://remote/activities/3", {"username": "alice", "status_id": NOTE_ID}, arrived())

    assert ("delete", (NOTE_ID,)) in fake_objects.calls
    assert ("remove_object", (NOTE_ID,)) in fake_memberships.calls


@pytest.mark.asyncio
async def test_snapshot_item_upserts_and_adds_the_membership(fake_objects, fake_memberships):
    await projection._apply_item(_payload())

    assert ("upsert", (STATUS["id"], NOTE_ID, ACTOR_URL, STATUS, "content", None, None)) in fake_objects.calls
    assert ("add", ("alice", NOTE_ID, False)) in fake_memberships.calls


@pytest.mark.asyncio
async def test_snapshot_item_without_an_actor_url_stores_an_empty_one(fake_objects, fake_memberships):
    await projection._apply_item({"username": "alice", "status_id": NOTE_ID, "status": STATUS})

    assert ("upsert", (STATUS["id"], NOTE_ID, "", STATUS, "content", None, None)) in fake_objects.calls


@pytest.mark.asyncio
async def test_create_from_the_timeline_topic_reaches_both_storages(fake_bus, fake_objects, fake_memberships):
    fake_bus.topic("timeline").messages = [(1,
                                            "Create",
                                            "https://remote/activities/1",
                                            datetime.now(timezone.utc),
                                            _payload())]

    await projection.rebuild()

    assert ("upsert", (STATUS["id"], NOTE_ID, ACTOR_URL, STATUS, "content", None, None)) in fake_objects.calls
    assert ("add", ("alice", NOTE_ID, False)) in fake_memberships.calls


@pytest.mark.asyncio
async def test_a_like_reference_becomes_a_reaction_edge(fake_objects, fake_memberships):
    reference = {"kind": "like", "url": NOTE_ID, "emoji": "🎉"}
    like = "https://remote/bob#react/3"

    await projection._on_store(like, _payload(reference=reference, status_id=like), arrived())

    assert ("upsert", (STATUS["id"], like, ACTOR_URL, STATUS, "like", NOTE_ID, "🎉")) in fake_objects.calls


@pytest.mark.asyncio
async def test_a_like_without_an_emoji_keeps_the_edge(fake_objects, fake_memberships):
    reference = {"kind": "like", "url": NOTE_ID, "emoji": ""}
    like = "https://remote/bob#like/3"

    await projection._on_store(like, _payload(reference=reference, status_id=like), arrived())

    assert ("upsert", (STATUS["id"], like, ACTOR_URL, STATUS, "like", NOTE_ID, "")) in fake_objects.calls


@pytest.mark.asyncio
async def test_a_like_from_the_timeline_topic_reaches_the_objects(fake_bus, fake_objects, fake_memberships):
    like = "https://remote/bob#react/3"
    fake_bus.topic("timeline").messages = [(1,
                                            "Like",
                                            like,
                                            datetime.now(timezone.utc),
                                            _payload(reference={"kind": "like", "url": NOTE_ID, "emoji": "🎉"},
                                                     status_id=like))]

    await projection.rebuild()

    assert ("upsert", (STATUS["id"], like, ACTOR_URL, STATUS, "like", NOTE_ID, "🎉")) in fake_objects.calls


@pytest.mark.asyncio
async def test_a_like_is_not_added_to_a_user_timeline(fake_bus, fake_objects, fake_memberships):
    like = "https://remote/bob#react/3"
    fake_bus.topic("timeline").messages = [(1,
                                            "Like",
                                            like,
                                            datetime.now(timezone.utc),
                                            _payload(reference={"kind": "like", "url": NOTE_ID, "emoji": "🎉"},
                                                     status_id=like))]

    await projection.rebuild()

    assert all(call[0] != "add" for call in fake_memberships.calls)


@pytest.mark.asyncio
async def test_a_private_message_is_still_added_to_the_user_timeline(fake_objects, fake_memberships):
    await projection._on_store("https://remote/activities/1",
                               {**_payload(), "visibility": "direct", "recipients": [LOCAL_ACTOR]},
                               arrived())

    assert ("add", ("alice", NOTE_ID, True)) in fake_memberships.calls


@pytest.mark.asyncio
@pytest.mark.parametrize("visibility", ["public", "followers", "direct"])
async def test_a_post_that_names_the_user_is_addressed_to_them(fake_objects, fake_memberships, visibility):
    await projection._on_store("https://remote/activities/1",
                               {**_payload(), "visibility": visibility, "recipients": [ACTOR_URL, LOCAL_ACTOR]},
                               arrived())

    assert fake_memberships.calls == [("add", ("alice", NOTE_ID, True))]


@pytest.mark.asyncio
async def test_a_post_that_names_somebody_else_here_is_not_addressed_to_the_user(fake_objects, fake_memberships):
    await projection._on_store("https://remote/activities/1",
                               {**_payload(username="bob"), "recipients": [LOCAL_ACTOR]},
                               arrived())

    assert fake_memberships.calls == [("add", ("bob", NOTE_ID, False))]


@pytest.mark.asyncio
async def test_a_boost_is_addressed_to_nobody(fake_objects, fake_memberships):
    announce = "https://remote/bob#announce/1"

    await projection._on_store(announce,
                               {**_payload(reference={"kind": "announce", "url": NOTE_ID}, status_id=announce),
                                "recipients": [LOCAL_ACTOR]},
                               arrived())

    assert fake_memberships.calls == [("add", ("alice", announce, False))]


@pytest.mark.asyncio
async def test_a_reply_that_names_the_user_is_addressed_to_them(fake_objects, fake_memberships):
    await projection._on_store("https://remote/activities/1",
                               {**_payload(reference={"kind": "reply", "url": "https://example.com/notes/0"}),
                                "recipients": [LOCAL_ACTOR]},
                               arrived())

    assert fake_memberships.calls == [("add", ("alice", NOTE_ID, True))]


@pytest.mark.asyncio
async def test_the_visibility_reaches_the_object_storage(fake_objects, fake_memberships):
    await projection._on_store("https://remote/activities/1",
                               {**_payload(), "visibility": "followers", "recipients": []},
                               arrived())

    assert fake_objects.audience[0]["visibility"] == "followers"


@pytest.mark.asyncio
async def test_the_recipients_reach_the_object_storage(fake_objects, fake_memberships):
    await projection._on_store("https://remote/activities/1",
                               {**_payload(), "visibility": "direct", "recipients": [LOCAL_ACTOR]},
                               arrived())

    assert fake_objects.audience[0]["recipients"] == [LOCAL_ACTOR]


@pytest.mark.asyncio
async def test_a_remote_recipient_is_not_recorded_because_it_cannot_read_here(fake_objects, fake_memberships):
    await projection._on_store("https://remote/activities/1",
                               {**_payload(), "visibility": "direct", "recipients": [ACTOR_URL, LOCAL_ACTOR]},
                               arrived())

    assert fake_objects.audience[0]["recipients"] == [LOCAL_ACTOR]


@pytest.mark.asyncio
async def test_the_instance_actor_is_not_recorded_either(fake_objects, fake_memberships):
    await projection._on_store("https://remote/activities/1",
                               {**_payload(), "visibility": "direct", "recipients": ["https://example.com/actor"]},
                               arrived())

    assert fake_objects.audience[0]["recipients"] == []


@pytest.mark.asyncio
@pytest.mark.parametrize("visibility, recipients", [("direct", [LOCAL_ACTOR]), ("followers", []), ("public", [])])
async def test_an_edit_of_a_post_that_never_arrived_shows_it_to_nobody_else(fake_objects, visibility, recipients):
    await projection._on_update("https://remote/activities/2",
                                {**_payload(), "visibility": visibility, "recipients": [ACTOR_URL, *recipients]},
                                arrived())

    assert (fake_objects.audience[0]["visibility"], fake_objects.audience[0]["recipients"]) == (visibility, recipients)


@pytest.mark.asyncio
async def test_a_payload_without_an_audience_is_taken_as_public(fake_objects, fake_memberships):
    await projection._on_store("https://remote/activities/1", _payload(), arrived())

    assert fake_objects.audience[0] == {"visibility": "public", "recipients": [], "emitted_at": STATUS["created_at"]}


@pytest.mark.asyncio
async def test_the_projection_prepares_both_of_its_storages(monkeypatch):
    prepared = []
    monkeypatch.setattr(as_objects, "init", AsyncMock(side_effect=lambda c: prepared.append(("as_objects", c))))
    monkeypatch.setattr(user_timeline, "init", AsyncMock(side_effect=lambda c: prepared.append(("timeline", c))))

    await projection.init({"host": "db"})

    assert prepared == [("as_objects", {"host": "db"}), ("timeline", {"host": "db"})]


@pytest.mark.asyncio
async def test_the_links_of_a_status_reach_the_object_storage(fake_objects, fake_memberships, fake_bus):
    await projection._on_store(NOTE_ID, _payload() | {"links": ["https://news.test/a"]}, arrived())

    assert ("replace_links", (NOTE_ID, ["https://news.test/a"])) in fake_objects.calls


@pytest.mark.asyncio
async def test_a_status_without_links_clears_them(fake_objects, fake_memberships, fake_bus):
    await projection._on_store(NOTE_ID, _payload(), arrived())

    assert ("replace_links", (NOTE_ID, [])) in fake_objects.calls


@pytest.mark.asyncio
async def test_an_edit_replaces_the_links(fake_objects, fake_bus):
    await projection._on_update(NOTE_ID, _payload() | {"links": ["https://news.test/b"]}, arrived())

    assert ("replace_links", (NOTE_ID, ["https://news.test/b"])) in fake_objects.calls


@pytest.mark.asyncio
async def test_the_links_of_a_snapshot_item_reach_the_object_storage(fake_objects, fake_memberships, fake_bus):
    await projection._apply_item(_payload() | {"links": ["https://news.test/a"]})

    assert ("replace_links", (NOTE_ID, ["https://news.test/a"])) in fake_objects.calls


@pytest.mark.asyncio
@pytest.mark.parametrize("published, shown",
                         [("1970-01-01T00:00:00.000Z", "2026-07-01T00:00:00.000Z"),
                          ("2026-06-30T00:00:00Z", "2026-06-30T00:00:00.000Z")])
async def test_a_share_is_dated_when_it_was_made_or_when_it_arrived(fake_objects, fake_memberships, published, shown):
    announce = "https://remote/bob#announce/1"
    await projection._on_store(announce,
                               _payload(status={**STATUS, "created_at": published},
                                        reference={"kind": "announce", "url": NOTE_ID},
                                        status_id=announce),
                               arrived())

    assert (fake_objects.calls[0] ==
            ("upsert",
             (status_id(datetime.fromisoformat(shown), 7, own=False),
              announce,
              ACTOR_URL,
              {**STATUS, "id": status_id(datetime.fromisoformat(shown), 7, own=False), "created_at": shown},
              "announce",
              NOTE_ID,
              None)))


@pytest.mark.asyncio
@pytest.mark.parametrize("verb", ["Create", "Update"])
async def test_a_post_takes_the_place_of_its_date_whichever_way_it_came(fake_bus, fake_objects, fake_memberships, verb):
    fake_bus.topic("timeline").messages = [(1, verb, "https://remote/activities/1", arrived(), _payload())]

    await projection.rebuild()

    assert (fake_objects.calls[1][1][0], fake_objects.audience[0]["emitted_at"]) == (STATUS["id"], STATUS["created_at"])


@pytest.mark.asyncio
async def test_a_reaction_takes_the_place_of_its_arrival(fake_objects):
    like = "https://remote/bob#react/3"
    await projection._on_react(like,
                               _payload(status={"id": STATUS["id"]},
                                        reference={"kind": "like", "url": NOTE_ID, "emoji": "🎉"},
                                        status_id=like),
                               arrived())

    assert fake_objects.calls[0][1][0] == status_id(arrived(), 7, own=False)


@pytest.mark.asyncio
async def test_a_post_keeps_the_date_of_its_author(fake_objects, fake_memberships):
    await projection._on_store(NOTE_ID, {**_payload(), "emitted_at": "2026-07-01T00:00:00+00:00"}, arrived())

    assert ("upsert", (STATUS["id"], NOTE_ID, ACTOR_URL, STATUS, "content", None, None)) in fake_objects.calls


@pytest.mark.asyncio
async def test_a_reply_keeps_the_date_of_its_author(fake_objects, fake_memberships):
    await projection._on_store(NOTE_ID,
                               {**_payload(reference={"kind": "reply", "url": "https://remote/notes/0"}),
                                "emitted_at": "2026-07-01T00:00:00+00:00"},
                               arrived())

    assert ("upsert", (STATUS["id"], NOTE_ID, ACTOR_URL, STATUS, "content", None, None)) in fake_objects.calls

