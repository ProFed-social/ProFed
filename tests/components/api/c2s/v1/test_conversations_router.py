# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from profed.components.api.c2s.shared.auth import current_user
from profed.components.api.c2s.v1.conversations import router as conversations_module
from profed.models.mastodon import Account, Status


def alice():
    return "https://example.com/actors/alice"


def bob():
    return "https://remote.example/actors/bob"


def account(actor_url):
    name = actor_url.rsplit("/", 1)[1]

    return Account(id="999", username=name, acct=f"{name}@remote.example", display_name=name, url=actor_url)


def message(mastodon_id, uri=None):
    return Status(id=mastodon_id,
                  account=account(bob()),
                  created_at="2026-01-01T00:00:00+00:00",
                  uri=uri or f"https://r/{mastodon_id}",
                  url=f"https://r/@bob/{mastodon_id}")


def talk(**changes):
    return {"id": 42, "accounts": [bob()], "last_message": "https://r/m4", "cursor": 400, **changes}


@pytest.fixture
def stores():
    async def entry(actor_url):
        return {"account": account(actor_url).model_dump()} if actor_url == bob() else None

    found = SimpleNamespace(conversations=Mock(conversations_of=AsyncMock(return_value=[]),
                                               messages_of=AsyncMock(return_value=[])),
                            objects=Mock(rows_for_urls=AsyncMock(return_value=[])),
                            accounts=Mock(get_by_actor_url=AsyncMock(side_effect=entry)),
                            made=AsyncMock(return_value=[]))
    shared = "profed.components.api.c2s.shared"

    with (patch(f"{shared}.conversations.storage.storage", AsyncMock(return_value=found.conversations)),
          patch(f"{shared}.statuses.as_objects.storage", AsyncMock(return_value=found.objects)),
          patch(f"{shared}.known_accounts.storage.storage", AsyncMock(return_value=found.accounts)),
          patch(f"{shared}.statuses.service.make_statuses", found.made)):
        yield found


@pytest.fixture
def client(stores):
    conversations_module.init({})
    app = FastAPI()
    app.include_router(conversations_module.router)
    app.dependency_overrides[current_user] = lambda: {"preferred_username": "alice"}

    return TestClient(app)


def test_conversations_lists_grouped_chats_with_accounts_and_last_status(client, stores):
    stores.conversations.conversations_of.return_value = [talk()]
    stores.objects.rows_for_urls.return_value = [{"url": "https://r/m4"}]
    stores.made.return_value = [message("10", "https://r/m4")]

    response = client.get("/conversations")

    assert response.status_code == 200
    data = response.json()
    assert len(data) == 1
    assert data[0]["id"] == "42"
    assert data[0]["unread"] is False
    assert data[0]["accounts"][0]["username"] == "bob"
    assert data[0]["last_status"]["id"] == "10"


def test_each_conversation_gets_its_own_last_status(client, stores):
    stores.conversations.conversations_of.return_value = [talk(id=42), talk(id=43, last_message="https://r/m9")]
    stores.made.return_value = [message("11", "https://r/m9"), message("10", "https://r/m4")]

    response = client.get("/conversations")

    assert [(entry["id"], entry["last_status"]["id"]) for entry in response.json()] == [("42", "10"), ("43", "11")]


def test_conversations_empty_when_user_has_none(client, stores):
    response = client.get("/conversations")

    assert response.status_code == 200
    assert response.json() == []
    stores.objects.rows_for_urls.assert_not_awaited()


def test_conversations_uses_a_placeholder_for_unknown_participants(client, stores):
    stores.conversations.conversations_of.return_value = [talk(accounts=[bob(), "https://other.example/users/zoe"])]

    response = client.get("/conversations")

    assert response.status_code == 200
    assert [entry["username"] for entry in response.json()[0]["accounts"]] == ["bob", "zoe"]


def test_conversation_messages_joins_the_conversation_with_the_objects(client, stores):
    stores.conversations.messages_of.return_value = [{"url": "https://r/root"}, {"url": "https://r/m1"}]
    stores.made.return_value = [message("1", "https://r/root"), message("2", "https://r/m1")]

    response = client.get("/conversations/42/messages")

    assert response.status_code == 200
    assert [status["uri"] for status in response.json()] == ["https://r/root", "https://r/m1"]


def test_the_messages_are_read_on_behalf_of_the_logged_in_user(client, stores):
    stores.conversations.messages_of.return_value = [{"url": "https://r/m1"}]

    client.get("/conversations/42/messages")

    stores.conversations.messages_of.assert_awaited_once_with("42", alice(), 40, None)
    stores.made.assert_awaited_once_with([{"url": "https://r/m1"}], alice())


def test_the_next_page_of_messages_is_the_older_one(client, stores):
    stores.made.return_value = [message("500"), message("400")]

    response = client.get("/conversations/42/messages")

    assert 'max_id=400>; rel="next"' in response.headers["Link"]
    assert 'since_id=500>; rel="prev"' in response.headers["Link"]


def test_a_conversation_without_messages_has_no_link_header(client):
    assert "Link" not in client.get("/conversations/42/messages").headers


def test_the_cursor_reaches_the_storage(client, stores):
    client.get("/conversations/42/messages?max_id=400&limit=7")

    stores.conversations.messages_of.assert_awaited_once_with("42", alice(), 7, "400")


def test_an_id_that_is_no_number_names_no_conversation(client, stores):
    response = client.get("/conversations/nonsense/messages")

    assert (response.status_code, response.json()) == (200, [])
    stores.conversations.messages_of.assert_not_awaited()


def test_the_last_messages_are_read_on_behalf_of_the_logged_in_user(client, stores):
    stores.conversations.conversations_of.return_value = [talk()]
    stores.objects.rows_for_urls.return_value = [{"url": "https://r/m4"}]

    client.get("/conversations")

    stores.objects.rows_for_urls.assert_awaited_once_with(["https://r/m4"], alice())
    stores.made.assert_awaited_once_with([{"url": "https://r/m4"}], alice())


def test_the_next_page_of_conversations_starts_before_the_last_message_of_the_oldest_one(client, stores):
    stores.conversations.conversations_of.return_value = [talk(cursor=900), talk(id=43, cursor=700)]

    response = client.get("/conversations?max_id=950&limit=2")

    assert 'max_id=700>; rel="next"' in response.headers["Link"]
    stores.conversations.conversations_of.assert_awaited_once_with(alice(), 2, "950")

