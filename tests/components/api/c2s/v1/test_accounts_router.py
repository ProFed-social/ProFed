# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest
from unittest.mock import AsyncMock, Mock, patch
from profed.core import message_bus
from fastapi import FastAPI
from fastapi.testclient import TestClient
from _fakes import configured
from profed.identity import account_id
from profed.models.mastodon import Account, Status
from profed.models.organization_facts import OrganizationFacts
from profed.components.api.c2s.v1.accounts import router as accounts_module
from profed.components.api.c2s.shared.auth import current_user, current_user_optional
from profed.core.message_bus.source_key import source_key

from _fakes import FakeMessageBus


CLAIMS = {"preferred_username": "alice", "sub": "alice"}


LOCAL_ACCOUNT = Account(id="1",
                        username="alice",
                        acct="alice@example.com",
                        display_name="Alice Example",
                        note="Software engineer",
                        url="https://example.com/actors/alice")

CRED_ACCOUNT = LOCAL_ACCOUNT.model_copy(update={"source": {"privacy": "public",
                                                           "sensitive": False,
                                                           "language": "en",
                                                           "note": "Software engineer",
                                                           "fields": [],
                                                           "follow_requests_count": 0}})


async def unmoved(account):
    return account


@pytest.fixture(autouse=True)
def nobody_moved():
    with patch("profed.components.api.c2s.v1.accounts.router.with_successor", new=unmoved):
        yield


@pytest.fixture
def client():
    accounts_module.init({})
    app = FastAPI()
    app.include_router(accounts_module.router)
    app.dependency_overrides[current_user] = lambda: CLAIMS
    return TestClient(app)


@pytest.fixture
def anon_client():
    accounts_module.init({})
    app = FastAPI()
    app.include_router(accounts_module.router)
    return TestClient(app)


def test_verify_credentials_returns_account(client):
    with configured({"profed": {"run": "api"}, "api": {"domain": "example.com"}}):
        with patch("profed.components.api.c2s.v1.accounts.router.credential_account",
                   new=AsyncMock(return_value=LOCAL_ACCOUNT)):
            response = client.get("/accounts/verify_credentials")

    assert response.status_code == 200
    data = response.json()
    assert data["username"] == "alice"
    assert data["display_name"] == "Alice Example"
    assert data["note"] == "Software engineer"
    assert data["acct"] == "alice@example.com"


def test_verify_credentials_asks_for_the_logged_in_account(client):
    found = AsyncMock(return_value=LOCAL_ACCOUNT)
    with patch("profed.components.api.c2s.v1.accounts.router.credential_account", found):
        client.get("/accounts/verify_credentials")

    found.assert_awaited_once_with("alice")


def test_verify_credentials_unknown_actor_returns_404(client):
    with configured({"profed": {"run": "api"}, "api": {"domain": "example.com"}}):
        with patch("profed.components.api.c2s.v1.accounts.router.credential_account", new=AsyncMock(return_value=None)):
            response = client.get("/accounts/verify_credentials")
    assert response.status_code == 404


def test_accounts_active_flag_set_after_init():
    accounts_module.init({})
    assert accounts_module.active is True


ROW = {"account_id": 123456,
       "acct":       "bob@remote.example",
       "actor_url":  "https://remote.example/actors/bob",
       "actor_data": {"type": "Person", "name": "Bob"}}


def test_follow_by_numeric_id_publishes_events(client):
    fake_bus = FakeMessageBus()

    with configured({"profed": {"run": "api"}, "api": {"domain": "example.com"}}):
        with patch("profed.components.api.c2s.v1.accounts.router._resolve_account",
                   AsyncMock(return_value=Account.from_actor(ROW["actor_data"],
                                                             acct=ROW["acct"],
                                                             uri=ROW["actor_url"],
                                                             url=ROW["actor_url"]))), \
             patch.object(message_bus, "_instance", fake_bus):
            response = client.post("/accounts/123456/follow")

    assert response.status_code == 200
    data = response.json()
    assert data["requested"] is True
    activities_events = fake_bus.topic("raw_activities").published
    assert len(activities_events) == 1
    assert activities_events[0]["event_type"] == "Follow"
    assert activities_events[0]["payload"]["activity"]["object"] == ROW["actor_url"]


def test_follow_publishes_followers_requested(client):
    fake_bus = FakeMessageBus()

    with configured({"profed": {"run": "api"}, "api": {"domain": "example.com"}}):
        with patch("profed.components.api.c2s.v1.accounts.router._resolve_account",
                   AsyncMock(return_value=Account.from_actor(ROW["actor_data"],
                                                             acct=ROW["acct"],
                                                             uri=ROW["actor_url"],
                                                             url=ROW["actor_url"]))), \
             patch.object(message_bus, "_instance", fake_bus):
            client.post("/accounts/123456/follow")

    events = fake_bus.topic("followers").published
    assert len(events) == 1
    assert events[0]["event_type"] == "requested"
    assert events[0]["object_id"] == "https://example.com/actors/alice|" + ROW["actor_url"]
    assert "follow_activity_id" in events[0]["payload"]


def test_follow_unknown_account_returns_404(client):
    with configured({"profed": {"run": "api"}, "api": {"domain": "example.com"}}):
        with patch("profed.components.api.c2s.v1.accounts.router._resolve_account", AsyncMock(return_value=None)):
            response = client.post("/accounts/999999/follow")

    assert response.status_code == 404


FLAGS_NONE = {42: {"following": False, "requested": False, "followed_by": False}}
FLAGS_REQUESTED = {42: {"following": False, "requested": True, "followed_by": False}}
FLAGS_FOLLOWING = {42: {"following": True, "requested": False, "followed_by": False}}
FLAGS_FOLLOWED_BY = {42: {"following": False, "requested": False, "followed_by": True}}


def _relationships_storage(flags):
    mock = AsyncMock()
    mock.relationships = AsyncMock(return_value=flags)
    return AsyncMock(return_value=mock)


def test_relationships_not_following(client):
    with configured({"profed": {"run": "api"}, "api": {"domain": "example.com"}}):
        with patch("profed.components.api.c2s.v1.accounts.router.follows_storage", _relationships_storage(FLAGS_NONE)):
            response = client.get("/accounts/relationships?id[]=42")

    assert response.status_code == 200
    data = response.json()
    assert data == [{"id": "42",
                     "following": False,
                     "requested": False,
                     "followed_by": False,
                     "blocking": False,
                     "muting": False,
                     "domain_blocking": False,
                     "endorsed": False,
                     "note": ""}]


def test_relationships_follow_requested(client):
    with configured({"profed": {"run": "api"}, "api": {"domain": "example.com"}}):
        with patch("profed.components.api.c2s.v1.accounts.router.follows_storage",
                   _relationships_storage(FLAGS_REQUESTED)):
            response = client.get("/accounts/relationships?id[]=42")

    assert response.status_code == 200
    data = response.json()
    assert data[0]["following"] is False
    assert data[0]["requested"] is True


def test_relationships_following(client):
    with configured({"profed": {"run": "api"}, "api": {"domain": "example.com"}}):
        with patch("profed.components.api.c2s.v1.accounts.router.follows_storage",
                   _relationships_storage(FLAGS_FOLLOWING)):
            response = client.get("/accounts/relationships?id[]=42")

    assert response.status_code == 200
    data = response.json()
    assert data[0]["following"] is True
    assert data[0]["requested"] is False


def test_relationships_followed_by(client):
    with configured({"profed": {"run": "api"}, "api": {"domain": "example.com"}}):
        with patch("profed.components.api.c2s.v1.accounts.router.follows_storage",
                   _relationships_storage(FLAGS_FOLLOWED_BY)):
            response = client.get("/accounts/relationships?id[]=42")

    assert response.status_code == 200
    data = response.json()
    assert data[0]["followed_by"] is True
    assert data[0]["following"] is False


def test_follow_requests_returns_pending_accounts(client):
    follows = AsyncMock()
    follows.follow_requests = AsyncMock(return_value=[{"follower": "bob@remote.example",
                                                       "follower_id": 123456,
                                                       "follow_activity_id": None}])

    with configured({"profed": {"run": "api"}, "api": {"domain": "example.com"}}):
        with patch("profed.components.api.c2s.v1.accounts.router.follows_storage", AsyncMock(return_value=follows)), \
             patch("profed.components.api.c2s.v1.accounts.router.lookup_by_acct",
                   AsyncMock(return_value=Account.from_actor(ROW["actor_data"],
                                                             acct=ROW["acct"],
                                                             uri=ROW["actor_url"],
                                                             url=ROW["actor_url"]))):
            response = client.get("/follow_requests")

    assert response.status_code == 200
    data = response.json()
    assert len(data) == 1
    assert data[0]["id"] == account_id(ROW["acct"])


def test_authorize_publishes_accepted_and_federates(client):
    fake_bus = FakeMessageBus()
    follows = AsyncMock()
    follows.get = AsyncMock(return_value={"follow_activity_id": "https://remote.example/follows/1"})

    with configured({"profed": {"run": "api"}, "api": {"domain": "example.com"}}):
        with patch("profed.components.api.c2s.v1.accounts.router.lookup_by_id",
                   AsyncMock(return_value=Account.from_actor(ROW["actor_data"],
                                                             acct=ROW["acct"],
                                                             uri=ROW["actor_url"],
                                                             url=ROW["actor_url"]))), \
             patch("profed.components.api.c2s.v1.accounts.router.follows_storage", AsyncMock(return_value=follows)), \
             patch.object(message_bus, "_instance", fake_bus):
            response = client.post("/follow_requests/123456/authorize")

    assert response.status_code == 200
    assert response.json()["followed_by"] is True
    followers = fake_bus.topic("followers").published
    assert followers[0]["event_type"] == "accepted"
    assert followers[0]["object_id"] == ROW["actor_url"] + "|https://example.com/actors/alice"
    assert fake_bus.topic("raw_activities").published[0]["event_type"] == "Accept"


def test_reject_publishes_rejected_and_federates(client):
    fake_bus = FakeMessageBus()
    follows = AsyncMock()
    follows.get = AsyncMock(return_value={"follow_activity_id": "https://remote.example/follows/1"})

    with configured({"profed": {"run": "api"}, "api": {"domain": "example.com"}}):
        with patch("profed.components.api.c2s.v1.accounts.router.lookup_by_id",
                   AsyncMock(return_value=Account.from_actor(ROW["actor_data"],
                                                             acct=ROW["acct"],
                                                             uri=ROW["actor_url"],
                                                             url=ROW["actor_url"]))), \
             patch("profed.components.api.c2s.v1.accounts.router.follows_storage", AsyncMock(return_value=follows)), \
             patch.object(message_bus, "_instance", fake_bus):
            response = client.post("/follow_requests/123456/reject")

    assert response.status_code == 200
    assert response.json()["followed_by"] is False
    assert fake_bus.topic("followers").published[0]["event_type"] == "rejected"
    assert fake_bus.topic("raw_activities").published[0]["event_type"] == "Reject"


def test_follow_publishes_follow_activity_id_consistently(client):
    fake_bus = FakeMessageBus()

    with configured({"profed": {"run": "api"}, "api": {"domain": "example.com"}}):
        with patch("profed.components.api.c2s.v1.accounts.router._resolve_account",
                   AsyncMock(return_value=Account.from_actor(ROW["actor_data"],
                                                             acct=ROW["acct"],
                                                             uri=ROW["actor_url"],
                                                             url=ROW["actor_url"]))), \
             patch.object(message_bus, "_instance", fake_bus):
            response = client.post("/accounts/123456/follow")

    assert response.status_code == 200
    follow_id = fake_bus.topic("followers").published[0]["payload"]["follow_activity_id"]
    assert follow_id.startswith("https://example.com/actors/alice#follows/")
    activities_events = fake_bus.topic("raw_activities").published
    assert activities_events[0]["object_id"] == follow_id


FOLLOWING_WITH_ACTIVITY_ID = {"account_id": 123456,
                              "following_user": "alice",
                              "accepted": False,
                              "follow_activity_id": "https://example.com/actors/alice#follows/test-uuid"}


def _mock_storage_with(row):
    mock = AsyncMock()
    mock.get = AsyncMock(return_value=row)
    return AsyncMock(return_value=mock)


def test_unfollow_returns_relationship(client):
    fake_bus = FakeMessageBus()

    with configured({"profed": {"run": "api"}, "api": {"domain": "example.com"}}):
        with patch("profed.components.api.c2s.v1.accounts.router._resolve_account",
                   AsyncMock(return_value=Account.from_actor(ROW["actor_data"],
                                                             acct=ROW["acct"],
                                                             uri=ROW["actor_url"],
                                                             url=ROW["actor_url"]))), \
             patch("profed.components.api.c2s.v1.accounts.router.follows_storage",
                   _mock_storage_with(FOLLOWING_WITH_ACTIVITY_ID)), \
             patch.object(message_bus, "_instance", fake_bus):
            response = client.post("/accounts/123456/unfollow")

    assert response.status_code == 200
    assert response.json() == {"id": account_id(ROW["acct"]), "following": False, "requested": False}
    assert fake_bus.topic("known_accounts").published == []


def test_unfollow_publishes_followers_deleted(client):
    fake_bus = FakeMessageBus()

    with configured({"profed": {"run": "api"}, "api": {"domain": "example.com"}}):
        with patch("profed.components.api.c2s.v1.accounts.router._resolve_account",
                   AsyncMock(return_value=Account.from_actor(ROW["actor_data"],
                                                             acct=ROW["acct"],
                                                             uri=ROW["actor_url"],
                                                             url=ROW["actor_url"]))), \
             patch("profed.components.api.c2s.v1.accounts.router.follows_storage",
                   _mock_storage_with(FOLLOWING_WITH_ACTIVITY_ID)), \
             patch.object(message_bus, "_instance", fake_bus):
            client.post("/accounts/123456/unfollow")

    events = fake_bus.topic("followers").published
    assert len(events) == 1
    assert events[0]["event_type"] == "deleted"
    assert events[0]["object_id"] == "https://example.com/actors/alice|" + ROW["actor_url"]


def test_unfollow_publishes_undo_follow_with_correct_follow_id(client):
    fake_bus = FakeMessageBus()

    with configured({"profed": {"run": "api"}, "api": {"domain": "example.com"}}):
        with patch("profed.components.api.c2s.v1.accounts.router._resolve_account",
                   AsyncMock(return_value=Account.from_actor(ROW["actor_data"],
                                                             acct=ROW["acct"],
                                                             uri=ROW["actor_url"],
                                                             url=ROW["actor_url"]))), \
             patch("profed.components.api.c2s.v1.accounts.router.follows_storage",
                   _mock_storage_with(FOLLOWING_WITH_ACTIVITY_ID)), \
             patch.object(message_bus, "_instance", fake_bus):
            response = client.post("/accounts/123456/unfollow")

    assert response.status_code == 200
    events = fake_bus.topic("raw_activities").published
    assert len(events) == 1
    assert events[0]["event_type"] == "Undo"
    activity = events[0]["payload"]["activity"]
    assert activity["actor"] == "https://example.com/actors/alice"
    obj = activity["object"]
    assert obj["type"] == "Follow"
    assert obj["id"] == FOLLOWING_WITH_ACTIVITY_ID["follow_activity_id"]
    assert obj["actor"] == "https://example.com/actors/alice"
    assert obj["object"] == ROW["actor_url"]


def test_unfollow_without_follow_activity_id_uses_fallback_id(client):
    fake_bus = FakeMessageBus()
    following_no_id = {**FOLLOWING_WITH_ACTIVITY_ID, "follow_activity_id": None}

    with configured({"profed": {"run": "api"}, "api": {"domain": "example.com"}}):
        with patch("profed.components.api.c2s.v1.accounts.router._resolve_account",
                   AsyncMock(return_value=Account.from_actor(ROW["actor_data"],
                                                             acct=ROW["acct"],
                                                             uri=ROW["actor_url"],
                                                             url=ROW["actor_url"]))), \
             patch("profed.components.api.c2s.v1.accounts.router.follows_storage",
                   _mock_storage_with(following_no_id)), \
             patch.object(message_bus, "_instance", fake_bus):
            response = client.post("/accounts/123456/unfollow")

    assert response.status_code == 200
    events = fake_bus.topic("raw_activities").published
    assert len(events) == 1
    assert events[0]["payload"]["activity"]["object"]["id"].endswith(f"#follows/{account_id(ROW['acct'])}")


def test_unfollow_unknown_account_returns_404(client):
    with configured({"profed": {"run": "api"}, "api": {"domain": "example.com"}}):
        with patch("profed.components.api.c2s.v1.accounts.router._resolve_account", AsyncMock(return_value=None)):
            response = client.post("/accounts/999999/unfollow")

    assert response.status_code == 404


ROW_FULL = {"account_id": 123456,
            "acct": "bob@remote.example",
            "actor_url": "https://remote.example/actors/bob",
            "actor_data": {"type": "Person",
                           "name": "Bob Example",
                           "summary": "A test user",
                           "icon": {"url": "https://remote.example/avatar.png"},
                           "image": {"url": "https://remote.example/header.png"},
                           "manuallyApprovesFollowers": False}}


ROW_FOLLOWING = {"account_id": 789,
                 "acct": "alice@other.example",
                 "actor_url": "https://other.example/actors/alice",
                 "actor_data": {"type": "Person", "name": "Alice"}}


def test_lookup_returns_account(client):
    with patch("profed.components.api.c2s.v1.accounts.router._resolve_account",
               AsyncMock(return_value=Account.from_actor(ROW_FULL["actor_data"],
                                                         acct=ROW_FULL["acct"],
                                                         uri=ROW_FULL["actor_url"],
                                                         url=ROW_FULL["actor_url"]))):
        response = client.get("/accounts/lookup?acct=bob@remote.example")

    assert response.status_code == 200
    data = response.json()
    assert data["id"] == account_id(ROW_FULL["acct"])
    assert data["username"] == "bob"
    assert data["acct"] == "bob@remote.example"


LOCAL_ROW = {"account_id": 7,
             "acct":       "alice@example.com",
             "actor_url":  "https://example.com/actors/alice",
             "actor_data": {"type": "Person", "name": "Alice"}}


def _count_storage(n):
    mock = AsyncMock()
    mock.count = AsyncMock(return_value=n)
    mock.count_followers = AsyncMock(return_value=n)
    mock.count_following = AsyncMock(return_value=n)
    return AsyncMock(return_value=mock)


def _follows_count_storage(followers, following):
    mock = AsyncMock()
    mock.count_followers = AsyncMock(return_value=followers)
    mock.count_following = AsyncMock(return_value=following)
    return AsyncMock(return_value=mock)


def test_lookup_local_account_includes_counts(client):
    with configured({"profed": {"run": "api"}, "api": {"domain": "example.com"}}):
        with patch("profed.components.api.c2s.v1.accounts.router._resolve_account",
                   AsyncMock(return_value=Account.from_actor(LOCAL_ROW["actor_data"],
                                                             acct=LOCAL_ROW["acct"],
                                                             uri=LOCAL_ROW["actor_url"],
                                                             url=LOCAL_ROW["actor_url"]))), \
             patch("profed.components.api.c2s.v1.accounts.router.user_statuses_storage", _count_storage(3)), \
             patch("profed.components.api.c2s.v1.accounts.router.follows_storage", _follows_count_storage(5, 2)):
            response = client.get("/accounts/lookup?acct=alice@example.com")

    assert response.status_code == 200
    data = response.json()
    assert data["statuses_count"] == 3
    assert data["followers_count"] == 5
    assert data["following_count"] == 2


def test_lookup_remote_account_keeps_zero_counts(client):
    with configured({"profed": {"run": "api"}, "api": {"domain": "example.com"}}):
        with patch("profed.components.api.c2s.v1.accounts.router._resolve_account",
                   AsyncMock(return_value=Account.from_actor(ROW_FULL["actor_data"],
                                                             acct=ROW_FULL["acct"],
                                                             uri=ROW_FULL["actor_url"],
                                                             url=ROW_FULL["actor_url"]))):
            response = client.get("/accounts/lookup?acct=bob@remote.example")

    assert response.status_code == 200
    data = response.json()
    assert data["statuses_count"] == 0
    assert data["followers_count"] == 0
    assert data["following_count"] == 0


def test_lookup_returns_404_when_not_found(client):
    with patch("profed.components.api.c2s.v1.accounts.router._resolve_account", AsyncMock(return_value=None)):
        response = client.get("/accounts/lookup?acct=nobody@example.com")

    assert response.status_code == 404


def test_get_account_returns_account(client):
    with patch("profed.components.api.c2s.v1.accounts.router._resolve_account",
               AsyncMock(return_value=Account.from_actor(ROW_FULL["actor_data"],
                                                         acct=ROW_FULL["acct"],
                                                         uri=ROW_FULL["actor_url"],
                                                         url=ROW_FULL["actor_url"]))):
        response = client.get("/accounts/123456")

    assert response.status_code == 200
    assert response.json()["id"] == account_id(ROW_FULL["acct"])


def test_get_account_returns_404_when_not_found(client):
    with patch("profed.components.api.c2s.v1.accounts.router._resolve_account", AsyncMock(return_value=None)):
        response = client.get("/accounts/999999")

    assert response.status_code == 404


def test_account_followers_returns_accounts(client):
    mock_followers = AsyncMock()
    mock_followers.get_followers = AsyncMock(return_value=["alice@other.example"])

    resolved = {"123456": Account.from_actor(ROW_FULL["actor_data"],
                                             acct=ROW_FULL["acct"],
                                             uri=ROW_FULL["actor_url"],
                                             url=ROW_FULL["actor_url"]),
                "alice@other.example": Account.from_actor(ROW_FOLLOWING["actor_data"],
                                                          acct=ROW_FOLLOWING["acct"],
                                                          uri=ROW_FOLLOWING["actor_url"],
                                                          url=ROW_FOLLOWING["actor_url"])}
    with patch("profed.components.api.c2s.v1.accounts.router._resolve_account",
               AsyncMock(side_effect=lambda query, _config: resolved.get(query))), \
         patch("profed.components.api.c2s.v1.accounts.router.follows_storage", AsyncMock(return_value=mock_followers)):
        response = client.get("/accounts/123456/followers")

    assert response.status_code == 200
    data = response.json()
    assert len(data) == 1
    assert data[0]["username"] == "alice"


def test_account_followers_skips_unknown_followers(client):
    mock_followers = AsyncMock()
    mock_followers.get_followers = AsyncMock(return_value=["unknown@gone.example"])

    resolved = {"123456": Account.from_actor(ROW_FULL["actor_data"],
                                             acct=ROW_FULL["acct"],
                                             uri=ROW_FULL["actor_url"],
                                             url=ROW_FULL["actor_url"])}
    with patch("profed.components.api.c2s.v1.accounts.router._resolve_account",
               AsyncMock(side_effect=lambda query, _config: resolved.get(query))), \
         patch("profed.components.api.c2s.v1.accounts.router.follows_storage", AsyncMock(return_value=mock_followers)):
        response = client.get("/accounts/123456/followers")

    assert response.status_code == 200
    assert response.json() == []


def test_account_followers_returns_404_when_account_not_found(client):
    with patch("profed.components.api.c2s.v1.accounts.router._resolve_account", AsyncMock(return_value=None)):
        response = client.get("/accounts/999999/followers")

    assert response.status_code == 404


def test_account_following_returns_accounts_for_known_user(client):
    mock_storage = AsyncMock()
    mock_storage.get_following = AsyncMock(return_value=["alice@other.example"])

    resolved = {"123456": Account.from_actor(ROW_FULL["actor_data"],
                                             acct=ROW_FULL["acct"],
                                             uri=ROW_FULL["actor_url"],
                                             url=ROW_FULL["actor_url"]),
                "alice@other.example": Account.from_actor(ROW_FOLLOWING["actor_data"],
                                                          acct=ROW_FOLLOWING["acct"],
                                                          uri=ROW_FOLLOWING["actor_url"],
                                                          url=ROW_FOLLOWING["actor_url"])}
    with patch("profed.components.api.c2s.v1.accounts.router._resolve_account",
               AsyncMock(side_effect=lambda query, _config: resolved.get(query))), \
         patch("profed.components.api.c2s.v1.accounts.router.follows_storage", AsyncMock(return_value=mock_storage)):
        response = client.get("/accounts/123456/following")

    assert response.status_code == 200
    data = response.json()
    assert len(data) == 1
    assert data[0]["id"] == account_id(ROW_FOLLOWING["acct"])
    assert data[0]["username"] == "alice"


def test_account_following_skips_unresolvable_accounts(client):
    mock_storage = AsyncMock()
    mock_storage.get_following = AsyncMock(return_value=["alice@other.example"])

    resolved = {"123456": Account.from_actor(ROW_FULL["actor_data"],
                                             acct=ROW_FULL["acct"],
                                             uri=ROW_FULL["actor_url"],
                                             url=ROW_FULL["actor_url"])}
    with patch("profed.components.api.c2s.v1.accounts.router._resolve_account",
               AsyncMock(side_effect=lambda query, _config: resolved.get(query))), \
         patch("profed.components.api.c2s.v1.accounts.router.follows_storage", AsyncMock(return_value=mock_storage)):
        response = client.get("/accounts/123456/following")

    assert response.status_code == 200
    assert response.json() == []


def test_account_following_returns_404_when_account_not_found(client):
    with patch("profed.components.api.c2s.v1.accounts.router._resolve_account", AsyncMock(return_value=None)):
        response = client.get("/accounts/999999/following")

    assert response.status_code == 404


def test_block_account_returns_relationship_with_blocking_true(client):
    response = client.post("/accounts/123/block")

    assert response.status_code == 200
    assert response.json()["blocking"] is True


def test_unblock_account_returns_relationship_with_blocking_false(client):
    response = client.post("/accounts/123/unblock")

    assert response.status_code == 200
    assert response.json()["blocking"] is False


def test_mute_account_returns_relationship_with_muting_true(client):
    response = client.post("/accounts/123/mute")

    assert response.status_code == 200
    assert response.json()["muting"] is True


def test_unmute_account_returns_relationship_with_muting_false(client):
    response = client.post("/accounts/123/unmute")

    assert response.status_code == 200
    assert response.json()["muting"] is False


def test_get_blocks_returns_empty_list(client):
    assert client.get("/blocks").json() == []


def test_get_mutes_returns_empty_list(client):
    assert client.get("/mutes").json() == []


def test_get_preferences_returns_defaults(client):
    with patch("profed.components.api.c2s.v1.accounts.router.preferences_storage",
               _mock_storage_with({"privacy": "public",
                                   "sensitive": False,
                                   "language": "en"})):
        response = client.get("/preferences")

    assert response.status_code == 200
    assert response.json()["posting:default:visibility"] == "public"
    assert response.json()["posting:default:language"] == "en"


def test_everyone_gets_their_own_preferences(client):
    get = AsyncMock(return_value={"privacy": "public", "sensitive": False, "language": "en"})
    with patch("profed.components.api.c2s.v1.accounts.router.preferences_storage",
               AsyncMock(return_value=Mock(get=get))):
        client.get("/preferences")

    get.assert_awaited_once_with("alice")


def test_update_credentials_returns_account(client):
    with patch("profed.components.api.c2s.v1.accounts.router.credential_account",
               AsyncMock(return_value=LOCAL_ACCOUNT)):
        response = client.patch("/accounts/update_credentials")

    assert response.status_code == 200
    assert response.json()["username"] == "alice"


def test_update_credentials_publishes_preferences(client):
    fake_bus = FakeMessageBus()

    with patch("profed.components.api.c2s.v1.accounts.router.credential_account",
               AsyncMock(return_value=CRED_ACCOUNT)), \
         patch.object(message_bus, "_instance", fake_bus):
        response = client.patch("/accounts/update_credentials",
                                data={"source[privacy]": "private",
                                      "source[sensitive]": "true",
                                      "source[language]": "de"})

    assert response.status_code == 200
    events = fake_bus.topic("preferences").published
    assert len(events) == 1
    assert events[0]["event_type"] == "updated"
    assert events[0]["object_id"] == "alice"
    assert events[0]["payload"] == {"privacy": "private", "sensitive": True, "language": "de"}
    source = response.json()["source"]
    assert source["privacy"] == "private"
    assert source["sensitive"] is True
    assert source["language"] == "de"


def test_update_credentials_rejects_invalid_privacy(client):
    with patch("profed.components.api.c2s.v1.accounts.router.credential_account", AsyncMock(return_value=CRED_ACCOUNT)):
        response = client.patch("/accounts/update_credentials", data={"source[privacy]": "loud"})

    assert response.status_code == 422


def test_the_first_save_creates_the_account(client):
    fake_bus = FakeMessageBus()

    with patch("profed.components.api.c2s.v1.accounts.router.credential_account", AsyncMock(return_value=None)), \
         patch.object(message_bus, "_instance", fake_bus):
        response = client.patch("/accounts/update_credentials",
                                data={"display_name": "Alice", "note": "Senior **Engineer**", "locked": "true"})

    assert response.status_code == 202
    [created] = fake_bus.topic("users").published
    assert (created["event_type"], created["object_id"]) == ("created", "alice")
    assert {key: created["payload"][key] for key in ("name", "summary", "locked")} == {
        "name": "Alice",
        "summary": "<p>Senior <strong>Engineer</strong></p>",
        "locked": True}
    assert "private_key_pem" in created["payload"]


def test_saving_twice_before_the_account_exists_creates_it_once(client):
    fake_bus = FakeMessageBus()

    with patch("profed.components.api.c2s.v1.accounts.router.credential_account", AsyncMock(return_value=None)), \
         patch.object(message_bus, "_instance", fake_bus):
        client.patch("/accounts/update_credentials", data={"display_name": "Alice"})
        client.patch("/accounts/update_credentials", data={"display_name": "Alice"})

    assert [event["event_type"] for event in fake_bus.topic("users").published] == ["created"]


def test_a_saved_profile_change_is_written_and_answered(client):
    fake_bus = FakeMessageBus()
    account = CRED_ACCOUNT.model_copy(update={"source": {**(CRED_ACCOUNT.source or {}), "note": "", "fields": []}})

    with patch("profed.components.api.c2s.v1.accounts.router.credential_account", AsyncMock(return_value=account)), \
         patch.object(message_bus, "_instance", fake_bus):
        response = client.patch("/accounts/update_credentials", data={"note": "Lead **Engineer**"})

    assert response.status_code == 200
    assert fake_bus.topic("users").published == [{"event_type": "profile_edited",
                                                  "object_id": "alice",
                                                  "payload": {"summary": "<p>Lead <strong>Engineer</strong></p>"}}]
    assert response.json()["source"]["note"] == "Lead **Engineer**"


def test_an_unchanged_profile_writes_nothing(client):
    fake_bus = FakeMessageBus()

    with patch("profed.components.api.c2s.v1.accounts.router.credential_account",
               AsyncMock(return_value=CRED_ACCOUNT)), \
         patch.object(message_bus, "_instance", fake_bus):
        response = client.patch("/accounts/update_credentials", data={"display_name": CRED_ACCOUNT.display_name})

    assert response.status_code == 200
    assert fake_bus.topic("users").published == []


def test_a_broken_resume_writes_nothing(client):
    fake_bus = FakeMessageBus()

    with patch("profed.components.api.c2s.v1.accounts.router.credential_account",
               AsyncMock(return_value=CRED_ACCOUNT)), \
         patch.object(message_bus, "_instance", fake_bus):
        response = client.patch("/accounts/update_credentials",
                                data={"source[privacy]": "private", "profed_resume": "not json"})

    assert response.status_code == 422
    assert fake_bus.topic("preferences").published == []
    assert fake_bus.topic("users").published == []


def test_get_featured_tags_returns_empty_list(client):
    assert client.get("/featured_tags").json() == []


def test_get_followed_tags_returns_empty_list(client):
    assert client.get("/followed_tags").json() == []


def test_get_suggestions_returns_empty_list(client):
    assert client.get("/suggestions").json() == []


def test_account_statuses_anonymous_returns_list(anon_client):
    store = AsyncMock(fetch_by_actor=AsyncMock(return_value=[]),
                      reply_counts=AsyncMock(return_value={}),
                      visible_among=AsyncMock(return_value=set()),
                      boost_stats=AsyncMock(return_value={}),
                      reaction_stats=AsyncMock(return_value={}),
                      reaction_breakdown=AsyncMock(return_value={}),
                      cards_for=AsyncMock(return_value={}))
    with configured({"profed": {"run": "api"}, "api": {"domain": "example.com"}}):
        with patch("profed.components.api.c2s.v1.accounts.router._resolve_account",
                   AsyncMock(return_value=Account.from_actor(ROW_FULL["actor_data"],
                                                             acct=ROW_FULL["acct"],
                                                             uri=ROW_FULL["actor_url"],
                                                             url=ROW_FULL["actor_url"]))), \
             patch("profed.components.api.c2s.shared.statuses.as_objects.storage", AsyncMock(return_value=store)), \
             patch("profed.components.api.c2s.shared.statuses.service.cached_multiple", AsyncMock(return_value={})):
            response = anon_client.get("/accounts/123456/statuses")

    assert response.status_code == 200
    assert response.json() == []


def test_account_statuses_returns_rendered_statuses(fake_bus, anon_client):
    activity = {"id": "https://example.com/actors/bob#create/1",
                "actor": "https://example.com/actors/bob",
                "object": {"id": "https://example.com/actors/bob/notes/1",
                           "content": "<p>hello world</p>",
                           "published": "2026-01-01T00:00:00.000Z"}}
    mastodon_id = str(source_key("activities").message_id(42).int)
    status = Status.from_activity(activity, status_id=mastodon_id).model_dump(exclude={"account"})
    actor_url = ROW_FULL["actor_url"]
    account = Account.from_actor(ROW_FULL["actor_data"], acct=ROW_FULL["acct"], uri=actor_url, url=actor_url)
    row = {"mastodon_id": int(mastodon_id),
           "url": activity["object"]["id"],
           "actor_url": actor_url,
           "kind": "content",
           "status": status,
           "content": {"status": status, "actor": actor_url, "url": "https://x/notes/1", "mastodon_id": status["id"]}}
    store = AsyncMock(fetch_by_actor=AsyncMock(return_value=[row]),
                      reply_counts=AsyncMock(return_value={}),
                      visible_among=AsyncMock(return_value=set()),
                      boost_stats=AsyncMock(return_value={}),
                      reaction_stats=AsyncMock(return_value={}),
                      reaction_breakdown=AsyncMock(return_value={}),
                      cards_for=AsyncMock(return_value={}))

    with configured({"profed": {"run": "api"}, "api": {"domain": "example.com"}}):
        with patch("profed.components.api.c2s.v1.accounts.router._resolve_account", AsyncMock(return_value=account)), \
             patch("profed.components.api.c2s.shared.statuses.as_objects.storage", AsyncMock(return_value=store)), \
             patch("profed.components.api.c2s.shared.statuses.service.cached_multiple",
                   AsyncMock(return_value={actor_url: account})):
            response = anon_client.get("/accounts/123456/statuses")

    assert response.status_code == 200
    data = response.json()
    assert len(data) == 1
    assert data[0]["content"] == "<p>hello world</p>"
    assert data[0]["id"] == mastodon_id


def test_lookup_returns_resume(anon_client):
    account = Account(id="2",
                      username="bob",
                      acct="bob@remote.example",
                      display_name="Bob",
                      url="https://remote.example/actors/bob",
                      resume={"skills": [{"name": "Python"}]})

    with configured({"profed": {"run": "api"}, "api": {"domain": "example.com"}}):
        with patch("profed.components.api.c2s.v1.accounts.router.lookup_by_acct", new=AsyncMock(return_value=account)):
            response = anon_client.get("/accounts/lookup?acct=bob@remote.example")

    assert response.json()["resume"]["skills"] == [{"name": "Python"}]


def test_verify_credentials_sanitises_note_but_keeps_source_raw(client):
    account = LOCAL_ACCOUNT.model_copy(update={
        "note":   "<p>rendered</p><script>evil</script>",
        "source": {"note": "raw <b>markup</b> the user typed", "privacy": "public"}})

    with configured({"profed": {"run": "api"}, "api": {"domain": "example.com"}}):
        with patch("profed.components.api.c2s.v1.accounts.router.credential_account",
                   new=AsyncMock(return_value=account)):
            response = client.get("/accounts/verify_credentials")

    data = response.json()
    assert data["note"] == "<p>rendered</p>"
    assert data["source"]["note"] == "raw <b>markup</b> the user typed"


def test_account_statuses_are_looked_up_by_the_actor_url(anon_client):
    account = Account.from_actor(ROW_FULL["actor_data"],
                                 acct=ROW_FULL["acct"],
                                 uri="https://remote.example/users/bob",
                                 url="https://remote.example/@bob")
    store = AsyncMock(fetch_by_actor=AsyncMock(return_value=[]),
                      reply_counts=AsyncMock(return_value={}),
                      visible_among=AsyncMock(return_value=set()),
                      boost_stats=AsyncMock(return_value={}),
                      reaction_stats=AsyncMock(return_value={}),
                      reaction_breakdown=AsyncMock(return_value={}),
                      cards_for=AsyncMock(return_value={}))

    with configured({"profed": {"run": "api"}, "api": {"domain": "example.com"}}):
        with patch("profed.components.api.c2s.v1.accounts.router._resolve_account", AsyncMock(return_value=account)), \
             patch("profed.components.api.c2s.shared.statuses.as_objects.storage", AsyncMock(return_value=store)):
            anon_client.get("/accounts/123456/statuses")

    assert store.fetch_by_actor.call_args[0][0] == "https://remote.example/users/bob"


def _profile_store(rows):
    return AsyncMock(fetch_by_actor=AsyncMock(return_value=rows),
                     reply_counts=AsyncMock(return_value={}),
                     visible_among=AsyncMock(return_value=set()),
                     boost_stats=AsyncMock(return_value={}),
                     reaction_stats=AsyncMock(return_value={}),
                     reaction_breakdown=AsyncMock(return_value={}),
                     cards_for=AsyncMock(return_value={}),
                     mastodon_ids_for=AsyncMock(return_value={}))


def test_the_profile_hands_the_cursor_to_the_storage(anon_client, fake_bus):
    store = _profile_store([])

    with configured({"profed": {"run": "api"}, "api": {"domain": "example.com"}}):
        with patch("profed.components.api.c2s.v1.accounts.router._resolve_account",
                   AsyncMock(return_value=_remote_account())), \
             patch("profed.components.api.c2s.shared.statuses.as_objects.storage", AsyncMock(return_value=store)):
            anon_client.get("/accounts/123456/statuses?max_id=400&since_id=100&limit=7")

    assert store.fetch_by_actor.call_args.kwargs == {"limit": 7, "max_id": "400", "since_id": "100", "viewer": None}


def test_the_profile_without_a_cursor_asks_for_the_front(anon_client, fake_bus):
    store = _profile_store([])

    with configured({"profed": {"run": "api"}, "api": {"domain": "example.com"}}):
        with patch("profed.components.api.c2s.v1.accounts.router._resolve_account",
                   AsyncMock(return_value=_remote_account())), \
             patch("profed.components.api.c2s.shared.statuses.as_objects.storage", AsyncMock(return_value=store)):
            anon_client.get("/accounts/123456/statuses")

    assert store.fetch_by_actor.call_args.kwargs == {"limit": 20, "max_id": None, "since_id": None, "viewer": None}


def _remote_account():
    return Account.from_actor(ROW["actor_data"],
                              acct=ROW["acct"],
                              uri="https://remote.example/users/bob",
                              url="https://remote.example/@bob")


def test_a_follow_edge_uses_the_actor_url(client, fake_bus):
    with configured({"profed": {"run": "api"}, "api": {"domain": "example.com"}}):
        with patch("profed.components.api.c2s.v1.accounts.router._resolve_account",
                   AsyncMock(return_value=_remote_account())), \
             patch.object(message_bus, "_instance", fake_bus):
            client.post("/accounts/123456/follow")

    edges = [message["object_id"] for message in fake_bus.topic("followers").published]
    assert edges == ["https://example.com/actors/alice|https://remote.example/users/bob"]


def test_a_follow_activity_targets_the_actor_url(client, fake_bus):
    with configured({"profed": {"run": "api"}, "api": {"domain": "example.com"}}):
        with patch("profed.components.api.c2s.v1.accounts.router._resolve_account",
                   AsyncMock(return_value=_remote_account())), \
             patch.object(message_bus, "_instance", fake_bus):
            client.post("/accounts/123456/follow")

    activity = fake_bus.topic("raw_activities").published[0]["payload"]["activity"]
    assert activity["object"] == "https://remote.example/users/bob"


def test_the_profile_is_read_on_behalf_of_the_logged_in_user(fake_bus):
    accounts_module.init({})
    app = FastAPI()
    app.include_router(accounts_module.router)
    app.dependency_overrides[current_user_optional] = lambda: CLAIMS
    store = _profile_store([])

    with configured({"profed": {"run": "api"}, "api": {"domain": "example.com"}}):
        with patch("profed.components.api.c2s.v1.accounts.router._resolve_account",
                   AsyncMock(return_value=_remote_account())), \
             patch("profed.components.api.c2s.shared.statuses.as_objects.storage", AsyncMock(return_value=store)):
            TestClient(app).get("/accounts/123456/statuses")

    assert store.fetch_by_actor.call_args.kwargs["viewer"] == "https://example.com/actors/alice"


def organization_account(**facts):
    return Account(id="3",
                   username="press",
                   acct="press@remote.example",
                   display_name="Press",
                   url="https://remote.example/@press",
                   uri="https://remote.example/actors/press",
                   organization=OrganizationFacts.model_validate({"slogan": "News", **facts}))


def acme():
    return {"uri": "https://remote.example/actors/acme", "acct": "acme@remote.example", "display_name": "Acme"}


@pytest.mark.parametrize("path, lookup", [("/accounts/lookup?acct=press@remote.example", "lookup_by_acct"),
                                          ("/accounts/3", "lookup_by_id")])
def test_a_single_account_shows_its_confirmed_relatives(anon_client, path, lookup):
    confirmed = AsyncMock(return_value=organization_account(parent=acme()))

    with configured({"profed": {"run": "api"}, "api": {"domain": "example.com"}}):
        with patch(f"profed.components.api.c2s.v1.accounts.router.{lookup}",
                   new=AsyncMock(return_value=organization_account())):
            with patch("profed.components.api.c2s.v1.accounts.router.with_relatives", new=confirmed):
                response = anon_client.get(path)

    assert (response.json()["organization"]["slogan"], response.json()["organization"]["parent"]["acct"]) == (
        "News", "acme@remote.example")
    assert confirmed.await_args_list[0].args[0].organization.parent is None


@pytest.mark.parametrize("path, lookup", [("/accounts/lookup?acct=press@remote.example", "lookup_by_acct"),
                                          ("/accounts/3", "lookup_by_id")])
def test_a_single_account_names_the_software_behind_its_fields(anon_client, path, lookup):
    def named(account):
        return account.model_copy(update={"fields": [{"name": "Code", "value": "https://g.test", "software": "gitea"}]})

    with configured({"profed": {"run": "api"}, "api": {"domain": "example.com"}}):
        with patch(f"profed.components.api.c2s.v1.accounts.router.{lookup}",
                   new=AsyncMock(return_value=organization_account())):
            with patch("profed.components.api.c2s.v1.accounts.router.with_relatives",
                       new=AsyncMock(side_effect=lambda account: account)):
                with patch("profed.components.api.c2s.v1.accounts.router.with_software",
                           new=AsyncMock(side_effect=named)):
                    response = anon_client.get(path)

    assert (response.json()["fields"][0]["software"], response.json()["organization"]["slogan"]) == ("gitea", "News")


@pytest.mark.parametrize("path, lookup", [("/accounts/lookup?acct=press@remote.example", "lookup_by_acct"),
                                          ("/accounts/3", "lookup_by_id")])
def test_a_single_account_shows_where_it_moved(anon_client, path, lookup):
    async def moved(account):
        return account.model_copy(update={"moved": LOCAL_ACCOUNT})

    with (configured({"profed": {"run": "api"}, "api": {"domain": "example.com"}}),
          patch(f"profed.components.api.c2s.v1.accounts.router.{lookup}",
                AsyncMock(return_value=organization_account())),
          patch("profed.components.api.c2s.v1.accounts.router.with_relatives", unmoved),
          patch("profed.components.api.c2s.v1.accounts.router.with_successor", moved)):
        shown = anon_client.get(path).json()

    assert (shown["acct"], shown["moved"]["acct"]) == ("press@remote.example", "alice@example.com")


def acting_claims():
    return {"preferred_username": "o1", "sub": "o1", "person": "alice", "organization": "o1"}


@pytest.fixture
def acting_client():
    accounts_module.init({})
    app = FastAPI()
    app.include_router(accounts_module.router)
    app.dependency_overrides[current_user] = acting_claims
    return TestClient(app)


def bob() -> Account:
    return Account.from_actor(ROW["actor_data"],
                              acct=ROW["acct"],
                              uri=ROW["actor_url"],
                              url="https://remote.example/@bob")


def carol() -> Account:
    return Account.from_actor({"type": "Person", "name": "Carol"},
                              acct="carol@example.com",
                              uri="https://example.com/actors/carol",
                              url="https://example.com/actors/carol")


def recorded(fake_bus, topic):
    return [(message["event_type"], message["payload"].get("person")) for message in fake_bus.topic(topic).published]


def followed(client, path):
    with patch("profed.components.api.c2s.v1.accounts.router._resolve_account", AsyncMock(return_value=bob())), \
         patch("profed.components.api.c2s.v1.accounts.router.follows_storage",
               _mock_storage_with(FOLLOWING_WITH_ACTIVITY_ID)):
        return client.post(f"/accounts/123456/{path}")


def decided(client, requester, decision):
    with patch("profed.components.api.c2s.v1.accounts.router.lookup_by_id", AsyncMock(return_value=requester)), \
         patch("profed.components.api.c2s.v1.accounts.router.follows_storage",
               _mock_storage_with({"follow_activity_id": "https://remote.example/follows/1"})):
        return client.post(f"/follow_requests/123456/{decision}")


def test_following_for_an_organization_records_the_person(acting_client, fake_bus):
    followed(acting_client, "follow")

    assert recorded(fake_bus, "raw_activities") == [("Follow", "alice")]
    assert recorded(fake_bus, "followers") == [("requested", "alice")]


def test_unfollowing_for_an_organization_records_the_person(acting_client, fake_bus):
    followed(acting_client, "unfollow")

    assert recorded(fake_bus, "raw_activities") == [("Undo", "alice")]
    assert recorded(fake_bus, "followers") == [("deleted", "alice")]


def test_following_for_oneself_records_nobody_else(client, fake_bus):
    followed(client, "follow")

    assert recorded(fake_bus, "raw_activities") == [("Follow", None)]
    assert recorded(fake_bus, "followers") == [("requested", None)]


def decisions() -> list[tuple[str, str, str]]:
    return [("authorize", "accepted", "Accept"), ("reject", "rejected", "Reject")]


@pytest.mark.parametrize("decision, edge, verb", decisions())
def test_a_remote_answer_for_an_organization_records_the_person(acting_client, fake_bus, decision, edge, verb):
    decided(acting_client, bob(), decision)

    assert recorded(fake_bus, "followers") == [(edge, "alice")]
    assert recorded(fake_bus, "raw_activities") == [(verb, "alice")]


def test_a_local_answer_for_an_organization_records_the_person(acting_client, fake_bus):
    decided(acting_client, carol(), "authorize")

    assert recorded(fake_bus, "followers") == [("accepted", "alice")]
    assert recorded(fake_bus, "raw_activities") == []


def test_an_answer_for_oneself_records_nobody_else(client, fake_bus):
    decided(client, bob(), "authorize")

    assert recorded(fake_bus, "followers") == [("accepted", None)]
    assert recorded(fake_bus, "raw_activities") == [("Accept", None)]


@pytest.mark.parametrize("decision", [decision for decision, _, _ in decisions()])
def test_an_answer_to_an_id_that_is_no_number_finds_nobody(client, decision):
    assert client.post(f"/follow_requests/carol/{decision}").status_code == 404


def edges(fake_bus):
    return [(message["event_type"], message["object_id"]) for message in fake_bus.topic("followers").published]


@pytest.mark.parametrize("path, event", [("follow", "requested"), ("unfollow", "deleted")])
def test_an_organization_follows_under_its_address(acting_client, fake_bus, path, event):
    followed(acting_client, path)

    assert edges(fake_bus) == [(event, f"https://example.com/actors/o1|{ROW['actor_url']}")]


@pytest.mark.parametrize("decision, edge, verb", decisions())
def test_an_answer_names_the_address_and_not_the_page_of_who_asked(acting_client, fake_bus, decision, edge, verb):
    decided(acting_client, bob(), decision)

    assert edges(fake_bus) == [(edge, f"{ROW['actor_url']}|https://example.com/actors/o1")]


def asked_of_the_follows(client, method, path, **answers):
    follows = AsyncMock(**{name: AsyncMock(return_value=answer) for name, answer in answers.items()})
    with (patch("profed.components.api.c2s.v1.accounts.router.follows_storage", AsyncMock(return_value=follows)),
          patch("profed.components.api.c2s.v1.accounts.router._resolve_account", AsyncMock(return_value=bob())),
          patch("profed.components.api.c2s.v1.accounts.router.lookup_by_id", AsyncMock(return_value=bob()))):
        assert client.request(method, path).status_code == 200
    return follows


def test_the_relationships_of_an_organization_are_those_of_its_address(acting_client):
    follows = asked_of_the_follows(acting_client,
                                   "GET",
                                   "/accounts/relationships?id[]=42",
                                   relationships=FLAGS_FOLLOWING)

    follows.relationships.assert_awaited_once_with("https://example.com/actors/o1", [42])


def test_the_follow_requests_of_an_organization_are_those_of_its_address(acting_client):
    follows = asked_of_the_follows(acting_client, "GET", "/follow_requests", follow_requests=[])

    follows.follow_requests.assert_awaited_once_with("https://example.com/actors/o1")


def test_an_undone_follow_is_looked_up_by_both_addresses(acting_client, fake_bus):
    follows = asked_of_the_follows(acting_client, "POST", "/accounts/42/unfollow", get=None)

    follows.get.assert_awaited_once_with("https://example.com/actors/o1", ROW["actor_url"])


def test_a_follow_request_is_looked_up_by_both_addresses(acting_client, fake_bus):
    follows = asked_of_the_follows(acting_client, "POST", "/follow_requests/42/authorize", get=None)

    follows.get.assert_awaited_once_with(ROW["actor_url"], "https://example.com/actors/o1")


def test_the_posts_of_an_organization_are_counted_under_its_address(client):
    counted = AsyncMock(count=AsyncMock(return_value=3))
    follows = AsyncMock(count_followers=AsyncMock(return_value=5), count_following=AsyncMock(return_value=2))
    amce = Account.from_actor({"type": "Organization", "name": "AMCE Solutions"},
                              acct="amce_@example.com",
                              uri="https://example.com/actors/o1",
                              url="https://example.com/@amce_")

    with (patch("profed.components.api.c2s.v1.accounts.router._resolve_account", AsyncMock(return_value=amce)),
          patch("profed.components.api.c2s.v1.accounts.router.with_relatives", AsyncMock(side_effect=lambda a: a)),
          patch("profed.components.api.c2s.v1.accounts.router.user_statuses_storage", AsyncMock(return_value=counted)),
          patch("profed.components.api.c2s.v1.accounts.router.follows_storage", AsyncMock(return_value=follows))):
        assert client.get("/accounts/lookup?acct=amce_").json()["statuses_count"] == 3

    counted.count.assert_awaited_once_with("o1")
    follows.count_followers.assert_awaited_once_with("https://example.com/actors/o1")
    follows.count_following.assert_awaited_once_with("https://example.com/actors/o1")


def amce_with_follows(client, path, **answers):
    follows = AsyncMock(**{name: AsyncMock(return_value=answer) for name, answer in answers.items()})
    amce = Account.from_actor({"type": "Organization"},
                              acct="amce_@example.com",
                              uri="https://example.com/actors/o1",
                              url="https://example.com/@amce_")
    accounts = {"7": amce, bob().uri: bob()}
    with (patch("profed.components.api.c2s.v1.accounts.router.follows_storage", AsyncMock(return_value=follows)),
          patch("profed.components.api.c2s.v1.accounts.router._resolve_account",
                AsyncMock(side_effect=lambda query, config: accounts.get(query)))):
        return client.get(path).json(), follows


@pytest.mark.parametrize("path, asked", [("followers", "get_followers"), ("following", "get_following")])
def test_lists_of_follows_are_read_by_address(client, path, asked):
    shown, follows = amce_with_follows(client,
                                       f"/accounts/7/{path}",
                                       **{asked: [bob().uri, "https://gone.example/users/nobody"]})

    assert [account["acct"] for account in shown] == [bob().acct]
    getattr(follows, asked).assert_awaited_once_with("https://example.com/actors/o1")


def test_a_request_is_recorded_before_it_is_sent(client):
    order = []

    def noting(name):
        return AsyncMock(side_effect=lambda *args, **details: order.append((name, args[0])))

    bob = LOCAL_ACCOUNT.model_copy(update={"uri": "https://remote.example/users/bob"})

    with (configured({"profed": {"run": "api"}, "api": {"domain": "example.com"}}),
          patch("profed.components.api.c2s.v1.accounts.router._resolve_account", AsyncMock(return_value=bob)),
          patch("profed.components.api.c2s.v1.accounts.router.publish_follower_edge", noting("edge")),
          patch("profed.components.api.c2s.v1.accounts.router.publish_raw_activity", noting("activity"))):
        assert client.post("/accounts/1/follow").status_code == 200

    assert order == [("edge", "requested"), ("activity", "Follow")]

