# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest
from unittest.mock import AsyncMock, Mock, patch
from profed.models.mastodon import Account
from fastapi import FastAPI
from fastapi.testclient import TestClient
from profed.components.api.c2s.v1.timelines import router as timelines_module
from profed.components.api.c2s.shared.statuses import user_timeline
from profed.components.api.c2s.shared.auth import current_user, current_user_optional


CLAIMS = {"preferred_username": "alice", "sub": "alice"}

NOTE_URL = "https://example.com/act/1"
BOOST_URL = "https://remote.example/carol/announce/1"
BOB_URL = "https://remote.example/actors/bob"
CAROL_URL = "https://remote.example/actors/carol"

STATUS = {"id": "424242",
          "created_at": "2026-01-01T00:00:00+00:00",
          "uri": NOTE_URL,
          "url": NOTE_URL,
          "content": "Hello!",
          "reblog": None,
          "mentions": [],
          "tags": []}

BOOST = {"id": "500",
         "created_at": "2026-01-02T00:00:00+00:00",
         "uri": BOOST_URL,
         "url": BOOST_URL,
         "content": "",
         "reblog": None,
         "mentions": [],
         "tags": []}

BOB = Account(id="999", username="bob", acct="bob@remote.example", display_name="Bob", url=BOB_URL)

CAROL = Account(id="777", username="carol", acct="carol@remote.example", display_name="Carol", url=CAROL_URL)


def _content_row():
    return {"mastodon_id": 424242,
            "url": NOTE_URL,
            "actor_url": BOB_URL,
            "kind": "content",
            "status": STATUS,
            "content": {"status": STATUS, "actor": BOB_URL, "url": NOTE_URL, "mastodon_id": STATUS["id"]}}


def _boost_row():
    return {"mastodon_id": 500,
            "url": BOOST_URL,
            "actor_url": CAROL_URL,
            "kind": "announce",
            "status": BOOST,
            "content": {"status": STATUS, "actor": BOB_URL, "url": NOTE_URL, "mastodon_id": STATUS["id"]}}


class FakeStorage:
    def __init__(self, rows):
        self._rows = rows

    async def fetch(self, username, viewer, limit=20, max_id=None, since_id=None):
        return self._rows


def _patched_accounts(mapping):
    return patch("profed.components.api.c2s.shared.statuses.service.cached_multiple", AsyncMock(return_value=mapping))


@pytest.fixture(autouse=True)
def no_boosts():
    with patch("profed.components.api.c2s.shared.statuses.as_objects.storage",
               AsyncMock(return_value=AsyncMock(boost_stats=AsyncMock(return_value={}),
                                                reply_counts=AsyncMock(return_value={}),
                                                visible_among=AsyncMock(return_value=set()),
                                                reaction_stats=AsyncMock(return_value={}),
                                                reaction_breakdown=AsyncMock(return_value={}),
                                                cards_for=AsyncMock(return_value={})))):
        yield


@pytest.fixture
def client():
    timelines_module.init({})
    backup = user_timeline._instance
    user_timeline._instance = FakeStorage([_content_row()])
    app = FastAPI()
    app.include_router(timelines_module.router)
    app.dependency_overrides[current_user] = lambda: CLAIMS
    app.dependency_overrides[current_user_optional] = lambda: CLAIMS

    yield TestClient(app)

    user_timeline._instance = backup


def test_home_timeline_returns_the_content_status(fake_bus, client):
    with _patched_accounts({BOB_URL: BOB}):
        response = client.get("/timelines/home")

    assert response.status_code == 200
    data = response.json()
    assert len(data) == 1
    assert data[0]["id"] == "424242"
    assert data[0]["content"] == "Hello!"
    assert data[0]["account"]["username"] == "bob"
    assert data[0]["reblog"] is None


def test_home_timeline_nests_a_boost_as_a_reblog(fake_bus, client):
    user_timeline._instance = FakeStorage([_boost_row()])

    with _patched_accounts({BOB_URL: BOB, CAROL_URL: CAROL}):
        response = client.get("/timelines/home")

    data = response.json()
    assert data[0]["account"]["username"] == "carol"
    assert data[0]["reblog"]["id"] == "424242"
    assert data[0]["reblog"]["content"] == "Hello!"
    assert data[0]["reblog"]["account"]["username"] == "bob"


def test_home_timeline_falls_back_to_a_placeholder_account(fake_bus, client):
    with _patched_accounts({}):
        response = client.get("/timelines/home")

    assert response.status_code == 200
    assert response.json()[0]["account"]["username"] == "bob"


def test_home_timeline_does_not_webfinger_on_read(fake_bus, client):
    with _patched_accounts({BOB_URL: BOB}) as cached:
        client.get("/timelines/home")

    cached.assert_awaited_once()


def test_home_timeline_empty(fake_bus, client):
    user_timeline._instance = FakeStorage([])

    with _patched_accounts({}):
        response = client.get("/timelines/home")

    assert response.status_code == 200
    assert response.json() == []


def test_timelines_active_flag_set_after_init():
    timelines_module.init({})
    assert timelines_module.active is True


def test_public_timeline_returns_empty_list(client):
    response = client.get("/timelines/public")

    assert response.status_code == 200
    assert response.json() == []


def test_public_timeline_accepts_local_flag(client):
    response = client.get("/timelines/public?local=true")

    assert response.status_code == 200
    assert response.json() == []


def test_hashtag_timeline_returns_empty_list(client):
    response = client.get("/timelines/tag/python")

    assert response.status_code == 200
    assert response.json() == []


def test_the_home_timeline_points_at_the_next_page(client, fake_bus):
    user_timeline._instance = FakeStorage([_content_row(), _boost_row()])

    with _patched_accounts({BOB_URL: BOB, CAROL_URL: CAROL}):
        response = client.get("/timelines/home")

    assert 'max_id=500>; rel="next"' in response.headers["Link"]
    assert 'since_id=424242>; rel="prev"' in response.headers["Link"]


def test_an_empty_home_timeline_has_no_link_header(client, fake_bus):
    user_timeline._instance = FakeStorage([])

    with _patched_accounts({}):
        response = client.get("/timelines/home")

    assert "Link" not in response.headers


def _anonymous_client():
    timelines_module.init({})
    app = FastAPI()
    app.include_router(timelines_module.router)
    app.dependency_overrides[current_user_optional] = lambda: None
    return TestClient(app)


def test_the_public_timeline_can_be_read_without_logging_in():
    assert _anonymous_client().get("/timelines/public").status_code == 200


def test_a_hashtag_timeline_can_be_read_without_logging_in():
    assert _anonymous_client().get("/timelines/tag/profed").status_code == 200


def test_the_home_timeline_still_needs_a_login():
    timelines_module.init({})
    app = FastAPI()
    app.include_router(timelines_module.router)

    assert TestClient(app).get("/timelines/home").status_code == 401


def test_the_home_timeline_is_read_on_behalf_of_its_owner(fake_bus, client):
    storage = Mock(fetch=AsyncMock(return_value=[]))
    made = AsyncMock(return_value=[])

    with (patch("profed.components.api.c2s.shared.statuses.user_timeline.storage", AsyncMock(return_value=storage)),
          patch("profed.components.api.c2s.shared.statuses.service.make_statuses", made)):
        client.get("/timelines/home")

    assert storage.fetch.await_args.args == ("alice", "https://example.com/actors/alice")
    made.assert_awaited_once_with([], "https://example.com/actors/alice")

