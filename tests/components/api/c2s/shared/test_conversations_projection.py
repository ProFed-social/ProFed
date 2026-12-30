# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime

import pytest

from profed.components.api.c2s.shared.conversations import projection, storage
from profed.identity import status_id_at


DIRECT = {"id": "500",
          "created_at": "2026-01-01T00:00:00.000Z",
          "visibility": "direct",
          "in_reply_to_id": "https://remote/notes/root",
          "mentions": [{"url": "https://s/bob"}, {"url": "https://s/carol"}]}

PUBLIC = {"id": "501",
          "created_at": "2026-01-01T00:00:00.000Z",
          "visibility": "public",
          "in_reply_to_id": None,
          "mentions": []}


def arrived():
    return datetime.fromisoformat("2026-01-02T00:00:00Z")


class RecordingStorage:
    def __init__(self):
        self.records: list[tuple] = []

    async def ensure_schema(self) -> None:
        pass

    async def record(self, *args) -> None:
        self.records.append(args)


@pytest.fixture
def fake_conversations():
    backup = storage._instance
    storage._instance = RecordingStorage()

    yield storage._instance

    storage._instance = backup


@pytest.mark.asyncio
async def test_records_a_direct_message(fake_conversations):
    await projection._on_store("obj",
                               {"status_id": "https://remote/notes/1",
                                "actor_url": "https://s/alice",
                                "status": DIRECT},
                               arrived())

    assert fake_conversations.records == [("https://remote/notes/1",
                                           "https://remote/notes/root",
                                           datetime.fromisoformat("2026-01-01T00:00:00.000Z"),
                                           status_id_at(datetime.fromisoformat("2026-01-01T00:00:00.000Z"), "500"),
                                           "https://s/alice",
                                           ["https://s/bob", "https://s/carol"])]


@pytest.mark.asyncio
async def test_skips_a_non_direct_message(fake_conversations):
    await projection._on_store("obj",
                               {"status_id": "https://remote/notes/2",
                                "actor_url": "https://s/alice",
                                "status": PUBLIC},
                               arrived())

    assert fake_conversations.records == []


@pytest.mark.asyncio
@pytest.mark.parametrize("published, moment",
                         [("2026-01-01T10:00:00", "2026-01-01T10:00:00.000Z"),
                          ("2099-01-01T00:00:00Z", "2026-01-02T00:00:00.000Z")])
async def test_a_message_has_the_place_it_has_in_a_timeline(fake_conversations, published, moment):
    await projection._on_store("obj",
                               {"status_id": "https://remote/notes/1",
                                "actor_url": "https://s/alice",
                                "status": {**DIRECT, "created_at": published}},
                               arrived())

    assert (fake_conversations.records[0][2:4] ==
            (datetime.fromisoformat(moment), status_id_at(datetime.fromisoformat(moment), "500")))


@pytest.mark.asyncio
@pytest.mark.parametrize("verb", ["Create", "Update"])
async def test_a_message_we_only_know_from_its_edit_belongs_to_the_conversation_too(fake_bus, fake_conversations, verb):
    fake_bus.topic("timeline").messages = [(1,
                                            verb,
                                            "https://remote/activities/1",
                                            arrived(),
                                            {"username": "bob",
                                             "status_id": "https://remote/notes/1",
                                             "actor_url": "https://s/alice",
                                             "status": DIRECT})]

    await projection.rebuild()

    assert [record[0] for record in fake_conversations.records] == ["https://remote/notes/1"]

