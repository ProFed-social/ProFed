# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest
from unittest.mock import patch, AsyncMock, Mock
from fastapi import FastAPI
from fastapi.testclient import TestClient
from _fakes import FakeOrganizations, configured, organization_row
from profed.components.api.c2s.v1.statuses import router as statuses_module
from profed.components.api.c2s.shared.statuses import as_objects, hidden
from profed.components.api.c2s.shared.auth import current_user, current_user_optional
from profed.models.mastodon import Account
from profed.models.organization_facts import OrganizationFacts
from profed.identity import account_id, actor_url_from_username, heuristic_acct
from profed.components.api.config import cfg


CLAIMS = {"preferred_username": "alice", "sub": "alice"}


@pytest.fixture(autouse=True)
def api_configured():
    with configured({"profed": {"run": "api"}, "api": {"domain": "example.com"}}):
        yield


@pytest.fixture
def client(fake_bus, fake_media_storage):
    statuses_module.init({"status_max_characters": "5000"})
    app = FastAPI()
    app.include_router(statuses_module.router)
    app.dependency_overrides[current_user] = lambda: CLAIMS
    app.dependency_overrides[current_user_optional] = lambda: CLAIMS
    return TestClient(app)


LOCAL_ACCOUNT = Account(id="1",
                        username="alice",
                        acct="alice@example.com",
                        display_name="Alice",
                        url="https://example.com/actors/alice")

NOTE_URL = "https://example.com/act/1"

ALICE_FOLLOWERS = "https://example.com/actors/alice/followers"

PUBLIC = "https://www.w3.org/ns/activitystreams#Public"

BOB_URL = "https://remote.example/actors/bob"

CAROL_URL = "https://remote.example/actors/carol"

BOB = Account(id="999", username="bob", acct="bob@remote.example", display_name="Bob", url=BOB_URL)

CAROL = Account(id="777", username="carol", acct="carol@remote.example", display_name="Carol", url=CAROL_URL)

NOTE_STATUS = {"id": "424242",
               "created_at": "2026-01-01T00:00:00+00:00",
               "uri": NOTE_URL,
               "url": NOTE_URL,
               "content": "Hello!",
               "reblog": None,
               "mentions": [],
               "tags": []}

BOOST_STATUS = {"id": "500",
                "created_at": "2026-01-02T00:00:00+00:00",
                "uri": "https://remote.example/carol/announce/1",
                "url": "https://remote.example/carol/announce/1",
                "content": "",
                "reblog": None,
                "mentions": [],
                "tags": []}


def _content_row():
    return {"visible": True,
            "mastodon_id": 424242,
            "url": NOTE_URL,
            "actor_url": BOB_URL,
            "kind": "content",
            "status": NOTE_STATUS,
            "content": {"status": NOTE_STATUS, "actor": BOB_URL, "url": NOTE_URL, "mastodon_id": NOTE_STATUS["id"]}}


def _boost_row():
    return {"visible": True,
            "mastodon_id": 500,
            "url": "https://remote.example/carol/announce/1",
            "actor_url": CAROL_URL,
            "kind": "announce",
            "status": BOOST_STATUS,
            "content": {"status": NOTE_STATUS, "actor": BOB_URL, "url": NOTE_URL, "mastodon_id": NOTE_STATUS["id"]}}


def _store_returning(row):
    return patch("profed.components.api.c2s.shared.statuses.as_objects.storage",
                 AsyncMock(return_value=Mock(get=AsyncMock(return_value=row),
                                             mastodon_ids_for=AsyncMock(return_value={}),
                                             reply_counts=AsyncMock(return_value={}),
                                             visible_among=AsyncMock(return_value=set()),
                                             boost_stats=AsyncMock(return_value={}),
                                             reaction_stats=AsyncMock(return_value={}),
                                             reaction_breakdown=AsyncMock(return_value={}),
                                             cards_for=AsyncMock(return_value={}))))


def _patched_accounts(mapping):
    return patch("profed.components.api.c2s.shared.statuses.service.cached_multiple", AsyncMock(return_value=mapping))


def test_create_status_publishes_activity(client, fake_bus):
    with patch("profed.components.api.c2s.v1.statuses.router.resolve_actor", AsyncMock(return_value=LOCAL_ACCOUNT)):
        response = client.post("/statuses", json={"status": "Hello Fediverse!"})

    assert response.status_code == 200
    published = fake_bus.topic("raw_activities").published
    assert len(published) == 1
    assert published[0]["event_type"] == "Create"
    assert published[0]["payload"]["username"] == "alice"
    assert published[0]["payload"]["activity"]["object"]["type"] == "Note"
    assert published[0]["payload"]["activity"]["object"]["content"] == "Hello Fediverse!"


def organization_account():
    return Account(id="2",
                   username="amce_",
                   acct="amce_@example.com",
                   display_name="AMCE",
                   url="https://example.com/actors/o1",
                   organization=OrganizationFacts())


def organization_claims():
    return {"preferred_username": "o1", "sub": "o1", "person": "alice", "organization": "o1"}


def answered_for_the_organization(fake_bus, fake_media_storage, **profile):
    statuses_module.init({"status_max_characters": "5000"})
    app = FastAPI()
    app.include_router(statuses_module.router)
    app.dependency_overrides[current_user] = lambda: organization_claims()
    with (patch("profed.components.api.c2s.shared.organizations.storage.storage",
                AsyncMock(return_value=FakeOrganizations([organization_row(**profile)]))),
          patch("profed.components.api.c2s.v1.statuses.router.resolve_actor",
                AsyncMock(side_effect=lambda name: LOCAL_ACCOUNT if name == "alice" else organization_account()))):
        response = TestClient(app).post("/statuses", json={"status": "We ship today"})

    assert response.status_code == 200
    return response.json()


def posted_for_the_organization(fake_bus, fake_media_storage, **profile):
    answered_for_the_organization(fake_bus, fake_media_storage, **profile)

    return fake_bus.topic("raw_activities").published[0]["payload"]


def test_the_answer_names_the_member_who_posted_for_the_organization(fake_bus, fake_media_storage):
    answer = answered_for_the_organization(fake_bus, fake_media_storage)

    assert (answer["account"]["username"], [member["username"] for member in answer["profed"]["attributed_to"]]) == (
        "amce_", ["alice"])


def test_the_answer_names_no_member_when_the_organization_does_not_credit_them(fake_bus, fake_media_storage):
    assert "attributed_to" not in answered_for_the_organization(fake_bus, fake_media_storage,
                                                                credit_members=False)["profed"]


def test_a_post_for_an_organization_names_the_organization_and_then_the_member(fake_bus, fake_media_storage):
    payload = posted_for_the_organization(fake_bus, fake_media_storage)

    assert payload["activity"]["actor"] == "https://example.com/actors/o1"
    assert payload["activity"]["object"]["attributedTo"] == ["https://example.com/actors/o1",
                                                             "https://example.com/actors/alice"]


def test_an_organization_that_does_not_credit_its_members_stands_alone(fake_bus, fake_media_storage):
    payload = posted_for_the_organization(fake_bus, fake_media_storage, credit_members=False)

    assert payload["activity"]["object"]["attributedTo"] == "https://example.com/actors/o1"


@pytest.mark.parametrize("credit", [True, False])
def test_the_member_who_posted_is_always_recorded(fake_bus, fake_media_storage, credit):
    payload = posted_for_the_organization(fake_bus, fake_media_storage, credit_members=credit)

    assert (payload["username"], payload["person"]) == ("o1", "alice")


def test_a_person_posts_alone_and_records_no_one_else(client, fake_bus):
    with patch("profed.components.api.c2s.v1.statuses.router.resolve_actor", AsyncMock(return_value=LOCAL_ACCOUNT)):
        client.post("/statuses", json={"status": "Hello"})

    payload = fake_bus.topic("raw_activities").published[0]["payload"]
    assert payload["activity"]["object"]["attributedTo"] == "https://example.com/actors/alice"
    assert "person" not in payload


def test_who_has_no_profile_yet_is_answered_with_a_placeholder(client, fake_bus):
    with patch("profed.components.api.c2s.v1.statuses.router.resolve_actor", AsyncMock(return_value=None)):
        response = client.post("/statuses", json={"status": "Hello"})

    assert (response.status_code, response.json()["account"]["acct"]) == (200, "alice@example.com")


def test_create_status_returns_status_object(client, fake_bus):
    with patch("profed.components.api.c2s.v1.statuses.router.resolve_actor", AsyncMock(return_value=LOCAL_ACCOUNT)):
        response = client.post("/statuses", json={"status": "Hello Fediverse!"})
    data = response.json()

    assert data["content"] == "Hello Fediverse!"
    assert data["visibility"] == "public"
    assert "id" in data
    assert data["account"]["username"] == "alice"


def test_create_status_too_long_returns_422(client, fake_bus):
    response = client.post("/statuses", json={"status": "x" * 5001})

    assert response.status_code == 422


def test_statuses_active_flag_set_after_init():
    statuses_module.init({})
    assert statuses_module.active is True


def test_create_status_activity_has_context_and_to(client, fake_bus):
    with patch("profed.components.api.c2s.v1.statuses.router.resolve_actor", AsyncMock(return_value=LOCAL_ACCOUNT)):
        client.post("/statuses", json={"status": "Hello Fediverse!"})

    activity = fake_bus.topic("raw_activities").published[0]["payload"]["activity"]
    assert activity["@context"] == ["https://www.w3.org/ns/activitystreams"]
    assert activity["to"] == ["https://www.w3.org/ns/activitystreams#Public"]
    assert activity["object"]["to"] == ["https://www.w3.org/ns/activitystreams#Public"]


def test_create_reply_sets_in_reply_to_and_direct_recipients(client, fake_bus):
    root = {"url": "https://remote.example/notes/root", "visible": True}

    async def by_actor_url(url):
        return {"acct": "bob-canonical@elsewhere.example"} if url == BOB_URL else None

    with patch("profed.components.api.c2s.v1.statuses.router.resolve_actor", AsyncMock(return_value=LOCAL_ACCOUNT)), \
         _store_returning(root), \
         patch("profed.components.api.c2s.shared.conversations.storage.storage",
               AsyncMock(return_value=Mock(recipients_for=AsyncMock(return_value=[BOB_URL, CAROL_URL])))), \
         patch("profed.components.api.c2s.shared.known_accounts.storage.storage",
               AsyncMock(return_value=Mock(get_by_actor_url=AsyncMock(side_effect=by_actor_url)))):
        response = client.post("/statuses", json={"status": "hi", "in_reply_to_id": "424242", "visibility": "direct"})

    assert response.status_code == 200
    obj = fake_bus.topic("raw_activities").published[0]["payload"]["activity"]["object"]
    assert obj["inReplyTo"] == "https://remote.example/notes/root"
    assert obj["to"] == [BOB_URL, CAROL_URL]
    names = {t["href"]: t["name"] for t in obj["tag"]}
    assert names[BOB_URL] == "@bob-canonical@elsewhere.example"
    assert names[CAROL_URL] == "@" + heuristic_acct(CAROL_URL)


def test_create_public_reply_mentions_the_parent_author(client, fake_bus):
    root = {"url": "https://remote.example/notes/root", "actor_url": BOB_URL, "visible": True}

    async def by_actor_url(url):
        return {"acct": "bob-canonical@elsewhere.example"} if url == BOB_URL else None

    with patch("profed.components.api.c2s.v1.statuses.router.resolve_actor", AsyncMock(return_value=LOCAL_ACCOUNT)), \
         _store_returning(root), \
         patch("profed.components.api.c2s.shared.known_accounts.storage.storage",
               AsyncMock(return_value=Mock(get_by_actor_url=AsyncMock(side_effect=by_actor_url)))):
        response = client.post("/statuses", json={"status": "hi", "in_reply_to_id": "424242", "visibility": "public"})

    assert response.status_code == 200
    obj = fake_bus.topic("raw_activities").published[0]["payload"]["activity"]["object"]
    assert obj["inReplyTo"] == "https://remote.example/notes/root"
    assert obj["cc"] == [ALICE_FOLLOWERS, BOB_URL]
    assert obj["to"] == ["https://www.w3.org/ns/activitystreams#Public"]
    names = {t["href"]: t["name"] for t in obj["tag"]}
    assert names[BOB_URL] == "@bob-canonical@elsewhere.example"


def test_get_status_returns_404(client, fake_bus):
    response = client.get("/statuses/some-id")

    assert response.status_code == 404


def _store_resolving_author(url):
    return patch("profed.components.api.c2s.shared.statuses.as_objects.storage",
                 AsyncMock(return_value=Mock(url_for_author=AsyncMock(return_value=url))))


def test_delete_status_publishes_delete_activity_for_the_note_url(client, fake_bus):
    with _store_resolving_author(NOTE_URL):
        response = client.delete("/statuses/424242")

    assert response.status_code == 200
    published = fake_bus.topic("raw_activities").published
    assert len(published) == 1
    assert published[0]["event_type"] == "Delete"
    assert published[0]["payload"]["username"] == "alice"
    assert published[0]["payload"]["activity"]["object"] == NOTE_URL


def test_delete_status_resolves_the_url_for_the_authenticated_author(client, fake_bus):
    store = Mock(url_for_author=AsyncMock(return_value=NOTE_URL))
    with patch("profed.components.api.c2s.shared.statuses.as_objects.storage", AsyncMock(return_value=store)):
        client.delete("/statuses/424242")

    store.url_for_author.assert_awaited_once_with("424242", actor_url_from_username("alice"))


def test_delete_status_returns_404_for_a_foreign_status(client, fake_bus):
    with _store_resolving_author(None):
        response = client.delete("/statuses/500")

    assert response.status_code == 404
    assert fake_bus.topic("raw_activities").published == []


def test_delete_status_returns_404_for_a_non_numeric_id(client, fake_bus):
    store = Mock(url_for_author=AsyncMock(return_value=NOTE_URL))
    with patch("profed.components.api.c2s.shared.statuses.as_objects.storage", AsyncMock(return_value=store)):
        response = client.delete("/statuses/notes-123")

    assert response.status_code == 404
    store.url_for_author.assert_not_awaited()
    assert fake_bus.topic("raw_activities").published == []


def _deleting_with_files(client, query, files):
    store = Mock(only_in=AsyncMock(return_value=files))

    with _store_resolving_author(NOTE_URL), \
         patch.object(statuses_module.media_attachment_storage, "storage", AsyncMock(return_value=store)), \
         patch.object(statuses_module, "owner_of", AsyncMock(return_value="alice")):
        return client.delete(f"/statuses/424242{query}"), store


def test_a_post_takes_its_files_along_on_request(client, fake_bus):
    response, store = _deleting_with_files(client, "?delete_media=true", ["a", "b"])

    assert (response.status_code, response.json()) == (200, {})
    store.only_in.assert_awaited_once_with("alice", NOTE_URL)
    assert [message["event_type"] for message in fake_bus.topic("raw_activities").published] == ["Delete"]
    assert [(message["event_type"], message["object_id"]) for message in fake_bus.topic("media").published] == \
           [("deleted", "a"), ("deleted", "b")]


@pytest.mark.parametrize("query", ["", "?delete_media=false"])
def test_a_post_leaves_its_files_behind_otherwise(client, fake_bus, query):
    _, store = _deleting_with_files(client, query, ["a", "b"])

    store.only_in.assert_not_awaited()
    assert fake_bus.topic("media").published == []
    assert [message["event_type"] for message in fake_bus.topic("raw_activities").published] == ["Delete"]


def test_status_context_returns_empty_context(client, fake_bus):
    response = client.get("/statuses/some-id/context")

    assert response.status_code == 200
    data = response.json()
    assert data["ancestors"] == []
    assert data["descendants"] == []


def _tree_row(url, parent=None, visible=True, mastodon_id="1", actor=None):
    status = {"created_at": "2026-10-01T12:00:00+00:00", "visibility": "public", "in_reply_to_id": parent}
    return {"url": url,
            "in_reply_to": parent,
            "visible": visible,
            "mastodon_id": mastodon_id,
            "emitted_at": "2026-10-01T12:00:00+00:00",
            "actor_url": (actor or f"{url}/author") if visible else None,
            "kind": "content" if visible else None,
            "status": status if visible else None,
            "content": {"mastodon_id": mastodon_id, "url": url, "status": status} if visible else None}


def test_status_context_walks_the_discussion_tree_excluding_the_status_itself(client, fake_bus):
    storage = Mock(get=AsyncMock(return_value={"url": "https://r/s", "visible": True}),
                   discussion_ancestors=AsyncMock(
                       return_value=[_tree_row("https://r/root", mastodon_id="0"),
                                     _tree_row("https://r/s", "https://r/root", True, "1")]),
                   discussion_of=AsyncMock(return_value=[_tree_row("https://r/s", mastodon_id="1"),
                                                         _tree_row("https://r/reply", "https://r/s", True, "2")]))
    make = AsyncMock(return_value=[])
    with patch("profed.components.api.c2s.shared.statuses.as_objects.storage", AsyncMock(return_value=storage)), \
         patch("profed.components.api.c2s.shared.statuses.service.make_statuses", make):
        response = client.get("/statuses/42/context")

    assert response.status_code == 200
    storage.discussion_ancestors.assert_awaited_once_with("https://r/s", viewer="https://example.com/actors/alice")
    storage.discussion_of.assert_awaited_once_with("https://r/s", viewer="https://example.com/actors/alice")
    assert [row["url"] for row in make.await_args_list[1].args[0]] == ["https://r/reply"]


def test_status_context_lists_the_descendants_depth_first(client, fake_bus):
    storage = Mock(get=AsyncMock(return_value={"url": "https://r/s", "visible": True}),
                   discussion_ancestors=AsyncMock(return_value=[]),
                   discussion_of=AsyncMock(return_value=[_tree_row("https://r/s", mastodon_id="1"),
                                                         _tree_row("https://r/a", "https://r/s", True, "2"),
                                                         _tree_row("https://r/b", "https://r/s", True, "3"),
                                                         _tree_row("https://r/a1", "https://r/a", True, "4")]))
    make = AsyncMock(return_value=[])
    with patch("profed.components.api.c2s.shared.statuses.as_objects.storage", AsyncMock(return_value=storage)), \
         patch("profed.components.api.c2s.shared.statuses.service.make_statuses", make):
        client.get("/statuses/42/context")

    assert [row["url"] for row in make.await_args_list[1].args[0]] == ["https://r/a", "https://r/a1", "https://r/b"]


def test_status_context_is_read_on_behalf_of_the_logged_in_user(client, fake_bus):
    storage = Mock(get=AsyncMock(return_value=None))

    with patch("profed.components.api.c2s.shared.statuses.as_objects.storage", AsyncMock(return_value=storage)):
        client.get("/statuses/42/context")

    assert storage.get.await_args.args == ("42", "https://example.com/actors/alice")


def test_status_context_puts_a_placeholder_where_a_subtree_is_hidden(client, fake_bus):
    storage = Mock(get=AsyncMock(return_value={"url": "https://r/s", "visible": True}),
                   discussion_ancestors=AsyncMock(return_value=[]),
                   discussion_of=AsyncMock(return_value=[_tree_row("https://r/s", mastodon_id="1"),
                                                         _tree_row("https://r/x", "https://r/s", False, "2"),
                                                         _tree_row("https://r/y", "https://r/x", True, "3")]))
    make = AsyncMock(return_value=[])
    with patch("profed.components.api.c2s.shared.statuses.as_objects.storage", AsyncMock(return_value=storage)), \
         patch("profed.components.api.c2s.shared.statuses.service.make_statuses", make):
        client.get("/statuses/42/context")

    handed = make.await_args_list[1].args[0]
    assert [row["url"] for row in handed] == ["https://r/x", "https://r/y"]
    assert handed[0]["content"]["status"]["content"] == hidden.HIDDEN_CONTENT


def test_the_mastodon_context_carries_no_structure(client, fake_bus):
    storage = Mock(get=AsyncMock(return_value={"url": "https://r/s", "visible": True}),
                   discussion_ancestors=AsyncMock(return_value=[_tree_row("https://r/s", mastodon_id="1")]),
                   discussion_of=AsyncMock(return_value=[_tree_row("https://r/s", mastodon_id="1")]))
    with patch("profed.components.api.c2s.shared.statuses.as_objects.storage", AsyncMock(return_value=storage)), \
         patch("profed.components.api.c2s.shared.statuses.service.make_statuses", AsyncMock(return_value=[])):
        response = client.get("/statuses/42/context")

    assert response.json() == {"ancestors": [], "descendants": []}


def test_the_ancestors_come_from_the_top_even_when_a_parent_arrived_later(client, fake_bus):
    storage = Mock(get=AsyncMock(return_value={"url": "https://r/s", "visible": True}),
                   discussion_ancestors=AsyncMock(return_value=[_tree_row("https://r/top", mastodon_id="9"),
                                                                _tree_row("https://r/mid", "https://r/top", True, "5"),
                                                                _tree_row("https://r/s", "https://r/mid", True, "7")]),
                   discussion_of=AsyncMock(return_value=[]))
    make = AsyncMock(return_value=[])
    with patch("profed.components.api.c2s.shared.statuses.as_objects.storage", AsyncMock(return_value=storage)), \
         patch("profed.components.api.c2s.shared.statuses.service.make_statuses", make):
        client.get("/statuses/42/context")

    assert [row["url"] for row in make.await_args_list[0].args[0]] == ["https://r/top", "https://r/mid"]


def discussion_store(chain, below, threads=None, counts=None):
    return Mock(get=AsyncMock(return_value={"url": chain[-1]["url"], "visible": True}),
                discussion_ancestors=AsyncMock(return_value=chain),
                discussion_of=AsyncMock(return_value=below),
                thread_of=AsyncMock(side_effect=lambda url, viewer: (threads or {})[url]),
                reply_counts=AsyncMock(return_value=counts or {}))


def centered_context(client, storage, levels="5"):
    make = AsyncMock(return_value=[])
    with patch("profed.components.api.c2s.shared.statuses.as_objects.storage", AsyncMock(return_value=storage)), \
         patch("profed.components.api.c2s.shared.statuses.service.make_statuses", make):
        response = client.get(f"/statuses/42/context?profed_levels={levels}")
    return response, make


def handed(make, call):
    return [row["url"] for row in make.await_args_list[call].args[0]]


def test_profed_levels_put_the_whole_thread_in_the_center_and_walk_below_its_head(client, fake_bus):
    chain = [_tree_row("https://r/a1", mastodon_id="1", actor="alice"),
             _tree_row("https://r/s", "https://r/a1", True, "2", actor="alice")]
    below = [*chain, _tree_row("https://r/b1", "https://r/a1", True, "3", actor="bob")]
    storage = discussion_store(chain, below)

    response, make = centered_context(client, storage)

    storage.discussion_of.assert_awaited_once_with("https://r/a1", viewer="https://example.com/actors/alice")
    storage.thread_of.assert_not_awaited()
    assert handed(make, 0) == []
    assert handed(make, 1) == ["https://r/a1", "https://r/b1"]
    assert response.json()["profed"]["focus"] == {"parts": ["1", "2"], "quote": None, "count": 1}


def test_profed_levels_bring_the_threads_above_whole(client, fake_bus):
    chain = [_tree_row("https://r/a1", mastodon_id="1", actor="alice"),
             _tree_row("https://r/b1", "https://r/a1", True, "3", actor="bob"),
             _tree_row("https://r/s", "https://r/b1", True, "4", actor="carol")]
    threads = {"https://r/a1": [chain[0],
                                _tree_row("https://r/a2", "https://r/a1", True, "2", actor="alice"),
                                _tree_row("https://r/a3", "https://r/a2", False, "5")],
               "https://r/b1": [chain[1]]}
    storage = discussion_store(chain, [chain[2]], threads, {"https://r/a1": 3})

    response, make = centered_context(client, storage)

    assert handed(make, 0) == ["https://r/a1", "https://r/a2", "https://r/b1"]
    storage.reply_counts.assert_awaited_once_with(["https://r/a1", "https://r/a2", "https://r/b1"])
    assert response.json()["profed"]["ancestors"] == [{"parts": ["1", "2"], "quote": None, "others": 1},
                                                      {"parts": ["3"], "quote": "1", "others": 0}]


def test_a_hidden_link_above_stays_a_placeholder_without_a_walk(client, fake_bus):
    chain = [_tree_row("https://r/x", mastodon_id="1", visible=False),
             _tree_row("https://r/s", "https://r/x", True, "2", actor="carol")]
    storage = discussion_store(chain, [chain[1]])

    _, make = centered_context(client, storage)

    storage.thread_of.assert_not_awaited()
    assert handed(make, 0) == ["https://r/x"]


def test_profed_levels_leave_out_what_lies_deeper(client, fake_bus):
    chain = [_tree_row("https://r/s", mastodon_id="1", actor="alice")]
    below = [chain[0],
             _tree_row("https://r/b1", "https://r/s", True, "2", actor="bob"),
             _tree_row("https://r/c1", "https://r/b1", True, "3", actor="carol")]

    response, make = centered_context(client, discussion_store(chain, below), levels="1")

    assert handed(make, 1) == ["https://r/b1"]
    assert response.json()["profed"]["replies"] == [{"parts": ["2"],
                                                     "parent": "1",
                                                     "level": 1,
                                                     "quote": None,
                                                     "count": 1}]


def many_replies(count):
    chain = [_tree_row("https://r/s", mastodon_id="1", actor="alice")]
    return chain, [chain[0], *(_tree_row(f"https://r/r{n}", "https://r/s", True, str(n)) for n in range(2, count + 2))]


def test_a_page_holds_twenty_units_and_points_to_the_next(client, fake_bus):
    chain, below = many_replies(25)

    response, make = centered_context(client, discussion_store(chain, below))

    profed = response.json()["profed"]
    assert len(profed["replies"]) == 20
    assert len(handed(make, 1)) == 20
    assert profed["focus"]["count"] == 25
    assert profed["next"] is not None


def test_the_next_page_skips_the_threads_above(client, fake_bus):
    chain = [_tree_row("https://r/a1", mastodon_id="1", actor="alice"),
             _tree_row("https://r/s", "https://r/a1", True, "2", actor="carol")]
    below = [chain[1], *(_tree_row(f"https://r/r{n}", "https://r/s", True, str(n)) for n in range(3, 28))]
    storage = discussion_store(chain, below, {"https://r/a1": [chain[0]]})
    first, _ = centered_context(client, storage)
    storage.thread_of.reset_mock()
    storage.reply_counts.reset_mock()

    response, make = centered_context(client, storage, f"5&profed_after={first.json()['profed']['next']}")

    storage.thread_of.assert_not_awaited()
    storage.reply_counts.assert_not_awaited()
    assert handed(make, 0) == []
    assert response.json()["profed"]["ancestors"] == []
    assert [unit["parts"] for unit in response.json()["profed"]["replies"]] == [[str(n)] for n in range(23, 28)]
    assert response.json()["profed"]["next"] is None


def test_an_empty_cursor_starts_from_the_beginning_without_the_threads_above(client, fake_bus):
    chain = [_tree_row("https://r/a1", mastodon_id="1", actor="alice"),
             _tree_row("https://r/s", "https://r/a1", True, "2", actor="carol")]
    storage = discussion_store(chain, [chain[1], _tree_row("https://r/b1", "https://r/s", True, "3")])

    response, _ = centered_context(client, storage, "5&profed_after=")

    storage.thread_of.assert_not_awaited()
    assert response.json()["profed"]["ancestors"] == []
    assert [unit["parts"] for unit in response.json()["profed"]["replies"]] == [["3"]]


def test_a_cursor_that_is_not_one_of_ours_is_refused(client, fake_bus):
    chain, below = many_replies(1)

    response, _ = centered_context(client, discussion_store(chain, below), "5&profed_after=bm9wZQ")

    assert response.status_code == 422


def test_profed_levels_outside_one_to_twenty_are_refused(client, fake_bus):
    assert client.get("/statuses/42/context?profed_levels=0").status_code == 422
    assert client.get("/statuses/42/context?profed_levels=21").status_code == 422


def test_favourite_returns_404(client, fake_bus):
    response = client.post("/statuses/some-id/favourite")

    assert response.status_code == 404


def test_reblog_returns_404(client, fake_bus):
    response = client.post("/statuses/some-id/reblog")

    assert response.status_code == 404


def _listed_status(**changes):
    return {"visible": True, "url": NOTE_URL, "content": {"url": NOTE_URL}, **changes}


def _store_listing(row=_listed_status(), **methods):
    return patch("profed.components.api.c2s.shared.statuses.as_objects.storage",
                 AsyncMock(return_value=Mock(get=AsyncMock(return_value=row), **methods)))


def _reactor(actor, mastodon_id):
    return {"actor_url": actor, "mastodon_id": mastodon_id}


def _account(username):
    return Account(id="1",
                   username=username,
                   acct=f"{username}@remote.example",
                   display_name=username,
                   url=f"https://remote.example/@{username}")


def test_favourited_by_lists_the_accounts_that_reacted(client, fake_bus):
    accounts = AsyncMock(return_value={"https://remote.example/users/bob": _account("bob")})
    rows = [_reactor("https://remote.example/users/bob", 500)]

    with _store_listing(reacted_by=AsyncMock(return_value=rows)), \
         patch("profed.components.api.c2s.v1.statuses.router.cached_multiple", accounts):
        response = client.get("/statuses/424242/favourited_by")

    assert response.status_code == 200
    assert [entry["username"] for entry in response.json()] == ["bob"]


def test_favourited_by_does_not_leak_the_cursor_into_the_body(client, fake_bus):
    accounts = AsyncMock(return_value={"https://remote.example/users/bob": _account("bob")})
    rows = [_reactor("https://remote.example/users/bob", 500)]

    with _store_listing(reacted_by=AsyncMock(return_value=rows)), \
         patch("profed.components.api.c2s.v1.statuses.router.cached_multiple", accounts):
        response = client.get("/statuses/424242/favourited_by")

    assert "mastodon_id" not in response.text


def test_favourited_by_points_at_the_next_and_previous_page(client, fake_bus):
    accounts = AsyncMock(return_value={"https://remote.example/users/bob": _account("bob"),
                                       "https://remote.example/users/carl": _account("carl")})
    rows = [_reactor("https://remote.example/users/carl", 500), _reactor("https://remote.example/users/bob", 400)]

    with _store_listing(reacted_by=AsyncMock(return_value=rows)), \
         patch("profed.components.api.c2s.v1.statuses.router.cached_multiple", accounts):
        response = client.get("/statuses/424242/favourited_by")

    assert 'max_id=400>; rel="next"' in response.headers["Link"]
    assert 'since_id=500>; rel="prev"' in response.headers["Link"]


def test_favourited_by_has_no_link_header_without_results(client, fake_bus):
    with _store_listing(reacted_by=AsyncMock(return_value=[])):
        response = client.get("/statuses/424242/favourited_by")

    assert "Link" not in response.headers


def test_favourited_by_asks_for_the_content_url_of_the_status(client, fake_bus):
    announced = _listed_status(url="https://remote.example/announces/1")
    store = Mock(get=AsyncMock(return_value=announced), reacted_by=AsyncMock(return_value=[]))

    with patch("profed.components.api.c2s.shared.statuses.as_objects.storage", AsyncMock(return_value=store)):
        client.get("/statuses/424242/favourited_by?limit=7&max_id=500")

    store.get.assert_awaited_once_with("424242", "https://example.com/actors/alice")
    store.reacted_by.assert_awaited_once_with(NOTE_URL, 7, "500", None)


def test_favourited_by_returns_404_for_an_unknown_status(client, fake_bus):
    with _store_listing(row=None, reacted_by=AsyncMock(return_value=[])):
        response = client.get("/statuses/424242/favourited_by")

    assert response.status_code == 404


@pytest.mark.parametrize("listing, query", [("favourited_by", "reacted_by"), ("reblogged_by", "boosted_by")])
def test_nobody_learns_who_reacted_to_a_post_they_cannot_read(client, fake_bus, listing, query):
    actors = AsyncMock(return_value=[_reactor("https://remote.example/users/bob", 500)])

    with _store_listing(row=_listed_status(visible=False), **{query: actors}):
        response = client.get(f"/statuses/424242/{listing}")

    assert response.status_code == 403
    actors.assert_not_awaited()


def test_favourited_by_returns_404_for_a_non_numeric_id(client, fake_bus):
    response = client.get("/statuses/some-id/reblogged_by")

    assert response.status_code == 404


def test_reblogged_by_lists_the_accounts_that_boosted(client, fake_bus):
    accounts = AsyncMock(return_value={"https://remote.example/users/carl": _account("carl")})

    with _store_listing(boosted_by=AsyncMock(return_value=[_reactor("https://remote.example/users/carl", 500)])), \
         patch("profed.components.api.c2s.v1.statuses.router.cached_multiple", accounts):
        response = client.get("/statuses/424242/reblogged_by")

    assert response.status_code == 200
    assert [entry["username"] for entry in response.json()] == ["carl"]


def test_bookmark_returns_404(client, fake_bus):
    response = client.post("/statuses/note-123/bookmark")

    assert response.status_code == 404


def test_unbookmark_returns_404(client, fake_bus):
    response = client.post("/statuses/note-123/unbookmark")

    assert response.status_code == 404


def test_create_status_sanitises_published_content(client, fake_bus):
    with patch("profed.components.api.c2s.v1.statuses.router.resolve_actor", AsyncMock(return_value=LOCAL_ACCOUNT)):
        client.post("/statuses", json={"status": "<p>hi</p><script>steal()</script>"})

    activity = fake_bus.topic("raw_activities").published[0]["payload"]["activity"]
    assert activity["object"]["content"] == "<p>hi</p>"


def test_create_status_returns_sanitised_content(client, fake_bus):
    with patch("profed.components.api.c2s.v1.statuses.router.resolve_actor", AsyncMock(return_value=LOCAL_ACCOUNT)):
        response = client.post("/statuses", json={"status": "<p>hi</p><script>steal()</script>"})

    assert response.json()["content"] == "<p>hi</p>"


def test_create_status_federates_sanitised_spoiler_as_summary(client, fake_bus):
    with patch("profed.components.api.c2s.v1.statuses.router.resolve_actor", AsyncMock(return_value=LOCAL_ACCOUNT)):
        client.post("/statuses", json={"status": "hi", "spoiler_text": "CW <script>x</script>spoiler"})

    obj = fake_bus.topic("raw_activities").published[0]["payload"]["activity"]["object"]
    assert obj["summary"] == "CW spoiler"


def test_create_status_without_spoiler_has_no_summary(client, fake_bus):
    with patch("profed.components.api.c2s.v1.statuses.router.resolve_actor", AsyncMock(return_value=LOCAL_ACCOUNT)):
        client.post("/statuses", json={"status": "hi"})

    obj = fake_bus.topic("raw_activities").published[0]["payload"]["activity"]["object"]
    assert "summary" not in obj


def test_create_status_returns_sanitised_spoiler_text(client, fake_bus):
    with patch("profed.components.api.c2s.v1.statuses.router.resolve_actor", AsyncMock(return_value=LOCAL_ACCOUNT)):
        response = client.post("/statuses", json={"status": "hi", "spoiler_text": "CW <script>x</script>!"})

    assert response.json()["spoiler_text"] == "CW !"


def test_create_status_does_not_federate_mentions(client, fake_bus):
    store = AsyncMock(get_by_acct=AsyncMock(return_value=None))
    with patch("profed.components.api.c2s.v1.statuses.router.resolve_actor", AsyncMock(return_value=LOCAL_ACCOUNT)), \
         patch("profed.components.api.c2s.shared.known_accounts.storage.storage", AsyncMock(return_value=store)):
        client.post("/statuses", json={"status": "hi @dave@remote.example"})

    activity = fake_bus.topic("raw_activities").published[0]["payload"]["activity"]
    assert "cc" not in activity
    assert activity["object"]["tag"] == []
    assert activity["object"]["cc"] == [ALICE_FOLLOWERS]


def test_create_status_response_linkifies_known_mention(client, fake_bus):
    store = AsyncMock(get_by_acct=AsyncMock(return_value={"actor_url": "https://remote.example/actors/dave"}))
    with patch("profed.components.api.c2s.v1.statuses.router.resolve_actor", AsyncMock(return_value=LOCAL_ACCOUNT)), \
         patch("profed.components.api.c2s.shared.known_accounts.storage.storage", AsyncMock(return_value=store)):
        response = client.post("/statuses", json={"status": "hi @dave@remote.example"})

    content = response.json()["content"]
    assert 'href="https://remote.example/actors/dave"' in content
    assert ">@dave</a>" in content


def test_create_status_response_leaves_unknown_mention_plain(client, fake_bus):
    store = AsyncMock(get_by_acct=AsyncMock(return_value=None))
    with patch("profed.components.api.c2s.v1.statuses.router.resolve_actor", AsyncMock(return_value=LOCAL_ACCOUNT)), \
         patch("profed.components.api.c2s.shared.known_accounts.storage.storage", AsyncMock(return_value=store)):
        response = client.post("/statuses", json={"status": "hi @ghost@nowhere.example"})

    assert response.json()["content"] == "hi @ghost@nowhere.example"


def test_create_status_topic_content_stays_unlinked_for_polish(client, fake_bus):
    store = AsyncMock(get_by_acct=AsyncMock(return_value={"actor_url": "https://remote.example/actors/dave"}))
    with patch("profed.components.api.c2s.v1.statuses.router.resolve_actor", AsyncMock(return_value=LOCAL_ACCOUNT)), \
         patch("profed.components.api.c2s.shared.known_accounts.storage.storage", AsyncMock(return_value=store)):
        client.post("/statuses", json={"status": "hi @dave@remote.example"})

    activity = fake_bus.topic("raw_activities").published[0]["payload"]["activity"]
    assert activity["object"]["content"] == "hi @dave@remote.example"


def test_create_status_response_sets_mentions(client, fake_bus):
    store = AsyncMock(get_by_acct=AsyncMock(return_value={"actor_url": "https://remote.example/actors/dave"}))
    with patch("profed.components.api.c2s.v1.statuses.router.resolve_actor", AsyncMock(return_value=LOCAL_ACCOUNT)), \
         patch("profed.components.api.c2s.shared.known_accounts.storage.storage", AsyncMock(return_value=store)):
        response = client.post("/statuses", json={"status": "hi @dave@remote.example"})
    assert response.json()["mentions"] == [{"id": account_id("dave@remote.example"),
                                            "username": "dave",
                                            "url": "https://remote.example/actors/dave",
                                            "acct": "dave@remote.example"}]


def test_get_status_returns_the_content_status(client):
    with _store_returning(_content_row()), _patched_accounts({BOB_URL: BOB}):
        response = client.get("/statuses/424242")

    assert response.status_code == 200
    data = response.json()
    assert data["id"] == "424242"
    assert data["content"] == "Hello!"
    assert data["account"]["username"] == "bob"
    assert data["reblog"] is None


def test_get_status_nests_a_boost_as_a_reblog(client):
    with _store_returning(_boost_row()), _patched_accounts({BOB_URL: BOB, CAROL_URL: CAROL}):
        response = client.get("/statuses/500")

    data = response.json()
    assert data["account"]["username"] == "carol"
    assert data["reblog"]["id"] == "424242"
    assert data["reblog"]["account"]["username"] == "bob"


def test_get_status_404_for_an_unknown_id(client):
    with _store_returning(None):
        response = client.get("/statuses/999")

    assert response.status_code == 404


def test_get_status_404_when_the_boost_target_is_unresolvable(client):
    with _store_returning({**_boost_row(), "content": None}):
        response = client.get("/statuses/500")

    assert response.status_code == 404


BOOSTED = {"visible": True,
           "mastodon_id": 424242,
           "url": "https://remote.example/notes/7",
           "actor_url": "https://remote.example/users/bob",
           "kind": "content",
           "status": {"id": "424242", "content": "<p>hello</p>"},
           "content": {"status": {"id": "424242", "content": "<p>hello</p>"},
                       "actor": "https://remote.example/users/bob",
                       "url": "https://remote.example/notes/7",
                       "mastodon_id": "424242"}}


def _store_with_reacted(own_reaction=None, stats=None):
    return patch("profed.components.api.c2s.shared.statuses.as_objects.storage",
                 AsyncMock(return_value=Mock(spec_set=as_objects._storage,
                                             get=AsyncMock(return_value=BOOSTED),
                                             mastodon_ids_for=AsyncMock(return_value={}),
                                             own_reaction=AsyncMock(return_value=own_reaction),
                                             reply_counts=AsyncMock(return_value={}),
                                             visible_among=AsyncMock(return_value=set()),
                                             boost_stats=AsyncMock(return_value={}),
                                             reaction_stats=AsyncMock(return_value=stats or {}),
                                             reaction_breakdown=AsyncMock(return_value={}),
                                             cards_for=AsyncMock(return_value={}))))


REACTION_STATS = {"https://remote.example/notes/7": {"n_of_reactions": 4, "reacted": True}}


def _like_url():
    return f"{actor_url_from_username('alice')}#like/7"


def own_like():
    return {"reaction_url": _like_url(), "emoji": ""}


def _favourite(client, own_reaction=None, stats=None):
    with _store_with_reacted(own_reaction=own_reaction, stats=stats), \
         patch("profed.components.api.c2s.shared.statuses.service.cached_multiple", AsyncMock(return_value={})):
        return client.post("/statuses/424242/favourite")


def _unfavourite(client, own_reaction, stats=None):
    with _store_with_reacted(own_reaction=own_reaction, stats=stats), \
         patch("profed.components.api.c2s.shared.statuses.service.cached_multiple", AsyncMock(return_value={})):
        return client.post("/statuses/424242/unfavourite")


def test_a_favourite_publishes_a_like(client, fake_bus):
    _favourite(client)

    published = fake_bus.topic("raw_activities").published
    assert [message["event_type"] for message in published] == ["Like"]
    assert published[0]["payload"]["activity"]["object"] == BOOSTED["content"]["url"]


def test_the_like_is_addressed_to_the_author(client, fake_bus):
    _favourite(client)

    assert fake_bus.topic("raw_activities").published[0]["payload"]["activity"]["to"] == \
        [BOOSTED["content"]["actor"]]


def test_a_favourite_of_an_already_liked_status_publishes_nothing(client, fake_bus):
    _favourite(client, own_reaction=own_like())

    assert fake_bus.topic("raw_activities").published == []


def test_a_favourite_reports_the_status_as_favourited(client, fake_bus):
    assert _favourite(client).json()["favourited"] is True


def test_a_favourite_raises_the_count(client, fake_bus):
    assert _favourite(client).json()["favourites_count"] == 1


def test_a_favourite_of_an_already_liked_status_does_not_raise_the_count(client, fake_bus):
    assert _favourite(client, own_reaction=own_like(), stats=REACTION_STATS).json()["favourites_count"] == 4


def test_an_unfavourite_undoes_the_like(client, fake_bus):
    _unfavourite(client, own_like())

    published = fake_bus.topic("raw_activities").published
    assert [message["event_type"] for message in published] == ["Undo"]
    assert published[0]["payload"]["activity"]["object"]["type"] == "Like"


def test_the_undo_carries_the_original_like_id(client, fake_bus):
    _unfavourite(client, own_like())

    assert fake_bus.topic("raw_activities").published[0]["payload"]["activity"]["object"]["id"] == _like_url()


def test_the_undo_of_a_like_is_addressed_to_the_author(client, fake_bus):
    _unfavourite(client, own_like())

    assert fake_bus.topic("raw_activities").published[0]["payload"]["activity"]["to"] == \
        [BOOSTED["content"]["actor"]]


def test_an_unfavourite_without_a_recorded_like_publishes_nothing(client, fake_bus):
    _unfavourite(client, None)

    assert fake_bus.topic("raw_activities").published == []


def test_an_unfavourite_lowers_the_recorded_count(client, fake_bus):
    assert _unfavourite(client, own_like(), stats=REACTION_STATS).json()["favourites_count"] == 3


def test_the_favourite_count_never_drops_below_zero(client, fake_bus):
    assert _unfavourite(client, None).json()["favourites_count"] == 0


def _store_with_boosted(boost_of=None, stats=None):
    return patch("profed.components.api.c2s.shared.statuses.as_objects.storage",
                 AsyncMock(return_value=Mock(get=AsyncMock(return_value=BOOSTED),
                                             mastodon_ids_for=AsyncMock(return_value={}),
                                             boost_of=AsyncMock(return_value=boost_of),
                                             reply_counts=AsyncMock(return_value={}),
                                             visible_among=AsyncMock(return_value=set()),
                                             boost_stats=AsyncMock(return_value=stats or {}),
                                             reaction_stats=AsyncMock(return_value={}),
                                             reaction_breakdown=AsyncMock(return_value={}),
                                             cards_for=AsyncMock(return_value={}))))


def _reblog(client):
    with _store_with_boosted(), patch("profed.components.api.c2s.shared.statuses.service.cached_multiple",
                                      AsyncMock(return_value={})):
        return client.post("/statuses/424242/reblog")


def test_a_reblog_publishes_an_announce(client, fake_bus):
    _reblog(client)

    published = fake_bus.topic("raw_activities").published
    assert [message["event_type"] for message in published] == ["Announce"]


def test_the_announce_points_at_the_boosted_note(client, fake_bus):
    _reblog(client)

    assert fake_bus.topic("raw_activities").published[0]["payload"]["activity"]["object"] == BOOSTED["content"]["url"]


def test_the_announce_is_public(client, fake_bus):
    _reblog(client)

    activity = fake_bus.topic("raw_activities").published[0]["payload"]["activity"]
    assert activity["to"] == ["https://www.w3.org/ns/activitystreams#Public"]


def test_the_announce_reaches_the_author_and_the_followers(client, fake_bus):
    _reblog(client)

    activity = fake_bus.topic("raw_activities").published[0]["payload"]["activity"]
    assert set(activity["cc"]) == {f"{actor_url_from_username('alice')}/followers", "https://remote.example/users/bob"}


BOOST_STATS = {"https://remote.example/notes/7": {"n_of_boosts": 4, "reblogged": True}}


def _announce_url():
    return f"{actor_url_from_username('alice')}#announce/7"


def _unreblog(client, boost_of):
    with _store_with_boosted(boost_of=boost_of), \
         patch("profed.components.api.c2s.shared.statuses.service.cached_multiple", AsyncMock(return_value={})):
        return client.post("/statuses/424242/unreblog")


def test_an_unreblog_undoes_the_announce(client, fake_bus):
    _unreblog(client, _announce_url())

    published = fake_bus.topic("raw_activities").published
    assert [message["event_type"] for message in published] == ["Undo"]
    assert published[0]["payload"]["activity"]["object"]["type"] == "Announce"


def test_a_reblog_of_an_unknown_status_is_not_found(client, fake_bus):
    store = Mock(get=AsyncMock(return_value=None))
    with patch("profed.components.api.c2s.shared.statuses.as_objects.storage", AsyncMock(return_value=store)):
        response = client.post("/statuses/999/reblog")

    assert response.status_code == 404
    assert fake_bus.topic("raw_activities").published == []


def test_a_reblog_reports_the_status_as_boosted(client, fake_bus):
    assert _reblog(client).json()["reblogged"] is True


def test_a_reblog_raises_the_count(client, fake_bus):
    assert _reblog(client).json()["reblogs_count"] == 1


def test_an_unreblog_reports_the_status_as_not_boosted(client, fake_bus):
    with _store_with_boosted(), patch("profed.components.api.c2s.shared.statuses.service.cached_multiple",
                                      AsyncMock(return_value={})):
        response = client.post("/statuses/424242/unreblog")

    assert response.json()["reblogged"] is False


def test_the_count_never_drops_below_zero(client, fake_bus):
    assert _unreblog(client, None).json()["reblogs_count"] == 0


def test_a_reblog_of_an_already_boosted_status_publishes_nothing(client, fake_bus):
    with _store_with_boosted(boost_of=_announce_url()), \
         patch("profed.components.api.c2s.shared.statuses.service.cached_multiple", AsyncMock(return_value={})):
        client.post("/statuses/424242/reblog")

    assert fake_bus.topic("raw_activities").published == []


def test_a_reblog_of_an_already_boosted_status_does_not_raise_the_count(client, fake_bus):
    with _store_with_boosted(boost_of=_announce_url(), stats=BOOST_STATS), \
         patch("profed.components.api.c2s.shared.statuses.service.cached_multiple", AsyncMock(return_value={})):
        response = client.post("/statuses/424242/reblog")

    assert response.json()["reblogs_count"] == 4


def test_the_undo_carries_the_original_announce_id(client, fake_bus):
    _unreblog(client, _announce_url())

    assert fake_bus.topic("raw_activities").published[0]["payload"]["activity"]["object"]["id"] == _announce_url()


def test_an_unreblog_without_a_recorded_boost_publishes_nothing(client, fake_bus):
    _unreblog(client, None)

    assert fake_bus.topic("raw_activities").published == []


def test_an_unreblog_lowers_the_recorded_count(client, fake_bus):
    with _store_with_boosted(boost_of=_announce_url(), stats=BOOST_STATS), \
         patch("profed.components.api.c2s.shared.statuses.service.cached_multiple", AsyncMock(return_value={})):
        response = client.post("/statuses/424242/unreblog")

    assert response.json()["reblogs_count"] == 3


def test_favourited_by_refuses_more_than_eighty(client, fake_bus):
    with _store_listing(reacted_by=AsyncMock(return_value=[])):
        response = client.get("/statuses/424242/favourited_by?limit=100000")

    assert response.status_code == 422


def test_favourited_by_refuses_less_than_one(client, fake_bus):
    with _store_listing(reacted_by=AsyncMock(return_value=[])):
        response = client.get("/statuses/424242/favourited_by?limit=-5")

    assert response.status_code == 422


def test_bookmarking_publishes_the_bookmark(client, fake_bus):
    row = {"visible": True,
           "mastodon_id": 424242,
           "url": NOTE_URL,
           "actor_url": "https://example.com/actors/bob",
           "kind": "content",
           "status": {"id": "424242", "content": "hi"},
           "content": {"mastodon_id": 424242,
                       "url": NOTE_URL,
                       "actor": "https://example.com/actors/bob",
                       "status": {"id": "424242", "content": "hi"}}}

    with patch("profed.components.api.c2s.shared.statuses.as_objects.storage",
               AsyncMock(return_value=Mock(get=AsyncMock(return_value=row),
                                           reply_counts=AsyncMock(return_value={}),
                                           visible_among=AsyncMock(return_value=set()),
                                           boost_stats=AsyncMock(return_value={}),
                                           reaction_stats=AsyncMock(return_value={}),
                                           reaction_breakdown=AsyncMock(return_value={}),
                                           cards_for=AsyncMock(return_value={}),
                                           mastodon_ids_for=AsyncMock(return_value={})))), \
         _patched_accounts({}):
        response = client.post("/statuses/424242/bookmark")

    published = fake_bus.topic("bookmarks").published[0]
    assert response.status_code == 200
    assert published["event_type"] == "added"
    assert published["payload"]["object_url"] == NOTE_URL
    assert response.json()["bookmarked"] is True


def test_unbookmarking_publishes_the_removal(client, fake_bus):
    row = {"visible": True,
           "mastodon_id": 424242,
           "url": NOTE_URL,
           "actor_url": "https://example.com/actors/bob",
           "kind": "content",
           "status": {"id": "424242", "content": "hi"},
           "content": {"mastodon_id": 424242,
                       "url": NOTE_URL,
                       "actor": "https://example.com/actors/bob",
                       "status": {"id": "424242", "content": "hi"}}}

    with patch("profed.components.api.c2s.shared.statuses.as_objects.storage",
               AsyncMock(return_value=Mock(get=AsyncMock(return_value=row),
                                           reply_counts=AsyncMock(return_value={}),
                                           visible_among=AsyncMock(return_value=set()),
                                           boost_stats=AsyncMock(return_value={}),
                                           reaction_stats=AsyncMock(return_value={}),
                                           reaction_breakdown=AsyncMock(return_value={}),
                                           cards_for=AsyncMock(return_value={}),
                                           mastodon_ids_for=AsyncMock(return_value={})))), \
         _patched_accounts({}):
        response = client.post("/statuses/424242/unbookmark")

    assert fake_bus.topic("bookmarks").published[0]["event_type"] == "removed"
    assert response.json()["bookmarked"] is False


def test_bookmarking_an_unknown_status_publishes_nothing(client, fake_bus):
    response = client.post("/statuses/some-id/bookmark")

    assert response.status_code == 404
    assert fake_bus.topic("bookmarks").published == []


def _posted(client, fake_bus, **body):
    with patch("profed.components.api.c2s.v1.statuses.router.resolve_actor", AsyncMock(return_value=LOCAL_ACCOUNT)), \
         patch("profed.components.api.c2s.shared.known_accounts.storage.storage",
               AsyncMock(return_value=AsyncMock(get_by_acct=AsyncMock(return_value=None)))):
        client.post("/statuses", json={"status": "hi", **body})

    return fake_bus.topic("raw_activities").published[0]["payload"]["activity"]["object"]


def test_a_public_status_goes_to_everybody_and_names_the_followers(client, fake_bus):
    obj = _posted(client, fake_bus, visibility="public")

    assert obj["to"] == [PUBLIC]
    assert obj["cc"] == [ALICE_FOLLOWERS]


def test_an_unlisted_status_swaps_the_two_around(client, fake_bus):
    obj = _posted(client, fake_bus, visibility="unlisted")

    assert obj["to"] == [ALICE_FOLLOWERS]
    assert obj["cc"] == [PUBLIC]


def test_a_private_status_reaches_the_followers_only(client, fake_bus):
    obj = _posted(client, fake_bus, visibility="private")

    assert obj["to"] == [ALICE_FOLLOWERS]
    assert obj["cc"] == []


def test_a_direct_status_without_a_reply_is_not_public(client, fake_bus):
    obj = _posted(client, fake_bus, visibility="direct")

    assert PUBLIC not in obj["to"] + obj["cc"]
    assert ALICE_FOLLOWERS not in obj["to"] + obj["cc"]


def test_a_direct_status_goes_to_the_mentioned_actor(client, fake_bus):
    known = AsyncMock(get_by_acct=AsyncMock(return_value={"actor_url": BOB_URL}))

    with patch("profed.components.api.c2s.v1.statuses.router.resolve_actor", AsyncMock(return_value=LOCAL_ACCOUNT)), \
         patch("profed.components.api.c2s.shared.known_accounts.storage.storage", AsyncMock(return_value=known)):
        client.post("/statuses", json={"status": "hi @bob@remote.example", "visibility": "direct"})

    obj = fake_bus.topic("raw_activities").published[0]["payload"]["activity"]["object"]
    assert obj["to"] == [BOB_URL]
    assert obj["cc"] == []


def test_get_status_asks_the_storage_on_behalf_of_the_logged_in_user(client, fake_bus):
    store = Mock(get=AsyncMock(return_value=None))

    with patch("profed.components.api.c2s.shared.statuses.as_objects.storage", AsyncMock(return_value=store)):
        client.get("/statuses/424242")

    assert store.get.await_args.args == ("424242", "https://example.com/actors/alice")


def test_reblogging_asks_the_storage_on_behalf_of_the_logged_in_user(client, fake_bus):
    store = Mock(get=AsyncMock(return_value=None))

    with patch("profed.components.api.c2s.shared.statuses.as_objects.storage", AsyncMock(return_value=store)):
        client.post("/statuses/424242/reblog")

    assert store.get.await_args.args == ("424242", "https://example.com/actors/alice")


def test_status_context_hides_what_the_viewer_may_not_see_above_the_status(client, fake_bus):
    storage = Mock(get=AsyncMock(return_value={"url": "https://r/s", "visible": True}),
                   discussion_ancestors=AsyncMock(return_value=[_tree_row("https://r/top", mastodon_id="1"),
                                                                _tree_row("https://r/mid", "https://r/top", False, "2"),
                                                                _tree_row("https://r/s", "https://r/mid", True, "3")]),
                   discussion_of=AsyncMock(return_value=[]))
    make = AsyncMock(return_value=[])
    with patch("profed.components.api.c2s.shared.statuses.as_objects.storage", AsyncMock(return_value=storage)), \
         patch("profed.components.api.c2s.shared.statuses.service.make_statuses", make):
        client.get("/statuses/42/context")

    handed = make.await_args_list[0].args[0]
    assert [row["url"] for row in handed] == ["https://r/top", "https://r/mid"]
    assert handed[1]["content"]["status"]["content"] == hidden.HIDDEN_CONTENT
    assert handed[1]["content"]["status"]["in_reply_to_id"] == "https://r/top"


def _store_returning_hidden():
    return patch("profed.components.api.c2s.shared.statuses.as_objects.storage",
                 AsyncMock(return_value=Mock(get=AsyncMock(return_value={"url": "https://r/s",
                                                                         "visible": False,
                                                                         "content": None}))))


def test_reading_a_status_the_viewer_may_not_see_is_forbidden(client):
    with _store_returning_hidden():
        assert client.get("/statuses/424242").status_code == 403


def test_a_status_that_does_not_exist_is_still_missing(client):
    with patch("profed.components.api.c2s.shared.statuses.as_objects.storage",
               AsyncMock(return_value=Mock(get=AsyncMock(return_value=None)))):
        assert client.get("/statuses/424242").status_code == 404


def test_boosting_a_status_the_viewer_may_not_see_is_forbidden(client, fake_bus):
    with _store_returning_hidden():
        assert client.post("/statuses/424242/reblog").status_code == 403


def test_the_context_of_a_status_the_viewer_may_not_see_is_forbidden(client):
    with _store_returning_hidden():
        assert client.get("/statuses/424242/context").status_code == 403


def test_the_logged_in_user_reaches_the_storage_as_the_viewer(client):
    storage = Mock(get=AsyncMock(return_value=None))

    with patch("profed.components.api.c2s.shared.statuses.as_objects.storage", AsyncMock(return_value=storage)):
        client.get("/statuses/424242")

    assert storage.get.await_args.args[1] == "https://example.com/actors/alice"


def _anonymous_client():
    statuses_module.init({"status_max_characters": "5000"})
    app = FastAPI()
    app.include_router(statuses_module.router)
    app.dependency_overrides[current_user_optional] = lambda: None
    return TestClient(app)


def test_a_public_status_can_be_read_without_logging_in(fake_bus):
    store = Mock(get=AsyncMock(return_value=None))

    with patch("profed.components.api.c2s.shared.statuses.as_objects.storage", AsyncMock(return_value=store)):
        response = _anonymous_client().get("/statuses/424242")

    assert response.status_code == 404
    assert store.get.await_args.args == ("424242", None)


def test_the_context_can_be_read_without_logging_in(fake_bus):
    store = Mock(get=AsyncMock(return_value=None))

    with patch("profed.components.api.c2s.shared.statuses.as_objects.storage", AsyncMock(return_value=store)):
        assert _anonymous_client().get("/statuses/424242/context").status_code == 200


def test_the_edit_history_can_be_read_without_logging_in(fake_bus):
    assert _anonymous_client().get("/statuses/424242/history").status_code == 404


def _media_row(file_id="m1",
               description="Ein Diagramm",
               width=1920,
               height=1080,
               content_type="image/jpeg",
               filename=None):
    return {"file_id": file_id,
            "url": f"https://example.com/media/{file_id}",
            "content_type": content_type,
            "description": description,
            "filename": filename,
            "width": width,
            "height": height}


def _patched_media(rows):
    storage = Mock()
    storage.owned_by = AsyncMock(return_value=rows)
    return patch("profed.components.api.c2s.shared.media.storage.storage", AsyncMock(return_value=storage))


def _post_with_media(client, media_ids, rows):
    with patch("profed.components.api.c2s.v1.statuses.router.resolve_actor", AsyncMock(return_value=LOCAL_ACCOUNT)), \
         _patched_media(rows):
        return client.post("/statuses", json={"status": "Look at this", "media_ids": media_ids})


def test_attached_media_is_federated_on_the_note(client, fake_bus):
    response = _post_with_media(client, ["m1"], [_media_row()])

    assert response.status_code == 200
    attachment = fake_bus.topic("raw_activities").published[0]["payload"]["activity"]["object"]["attachment"]
    assert attachment == [{"type": "Image",
                           "mediaType": "image/jpeg",
                           "url": "https://example.com/media/m1",
                           "name": "Ein Diagramm",
                           "width": 1920,
                           "height": 1080,
                           "preview": {"type": "Image", "url": "https://fake.example.com/m1_preview"},
                           "icon": {"type": "Image", "url": "https://fake.example.com/m1_icon"}}]


def test_an_image_claims_both_the_preview_and_the_square_icon(client, fake_bus):
    _post_with_media(client, ["m1"], [_media_row()])

    attachment = fake_bus.topic("raw_activities").published[0]["payload"]["activity"]["object"]["attachment"][0]

    assert attachment["preview"]["url"].endswith("_preview")
    assert attachment["icon"]["url"].endswith("_icon")


def test_a_document_claims_neither(client, fake_bus):
    _post_with_media(client, ["m1"], [_media_row(content_type="application/pdf")])

    attachment = fake_bus.topic("raw_activities").published[0]["payload"]["activity"]["object"]["attachment"][0]

    assert "preview" not in attachment
    assert "icon" not in attachment


def test_attached_media_comes_back_on_the_created_status(client, fake_bus):
    response = _post_with_media(client, ["m1"], [_media_row()])
    attachments = response.json()["media_attachments"]

    assert len(attachments) == 1
    assert attachments[0]["type"] == "image"
    assert attachments[0]["description"] == "Ein Diagramm"
    assert attachments[0]["meta"]["original"] == {"width": 1920, "height": 1080}


def test_media_keeps_the_order_the_author_chose(client, fake_bus):
    rows = [_media_row("second"), _media_row("first")]

    response = _post_with_media(client, ["first", "second"], rows)

    urls = [item["url"] for item in response.json()["media_attachments"]]
    assert urls == ["https://example.com/media/first", "https://example.com/media/second"]


def test_media_of_another_uploader_is_refused(client, fake_bus):
    response = _post_with_media(client, ["not-mine"], [])

    assert response.status_code == 422
    assert fake_bus.topic("raw_activities").published == []


def test_an_alt_text_that_was_never_given_is_left_off_the_attachment(client, fake_bus):
    _post_with_media(client, ["m1"], [_media_row(description=None)])

    attachment = fake_bus.topic("raw_activities").published[0]["payload"]["activity"]["object"]["attachment"]
    assert "name" not in attachment[0]


def test_each_attachment_is_federated_with_the_type_of_its_medium(client, fake_bus):
    rows = [_media_row("m1", content_type="video/mp4"),
            _media_row("m2", content_type="audio/mpeg"),
            _media_row("m3", content_type="application/pdf")]

    _post_with_media(client, ["m1", "m2", "m3"], rows)

    attachment = fake_bus.topic("raw_activities").published[0]["payload"]["activity"]["object"]["attachment"]
    assert [entry["type"] for entry in attachment] == ["Video", "Audio", "Document"]


def test_an_attachment_of_an_unknown_medium_stays_a_document(client, fake_bus):
    _post_with_media(client, ["m1"], [_media_row("m1", content_type="application/x-whatever")])

    attachment = fake_bus.topic("raw_activities").published[0]["payload"]["activity"]["object"]["attachment"]
    assert attachment[0]["type"] == "Document"


def test_the_filename_is_federated_so_a_document_can_be_named(client, fake_bus):
    _post_with_media(client, ["m1"], [_media_row("m1", content_type="application/pdf", filename="Jahresbericht.pdf")])

    attachment = fake_bus.topic("raw_activities").published[0]["payload"]["activity"]["object"]["attachment"]
    assert attachment[0]["filename"] == "Jahresbericht.pdf"


def test_an_attachment_without_a_filename_federates_none(client, fake_bus):
    _post_with_media(client, ["m1"], [_media_row()])

    attachment = fake_bus.topic("raw_activities").published[0]["payload"]["activity"]["object"]["attachment"]
    assert "filename" not in attachment[0]


def test_the_note_declares_the_term_it_uses_for_the_filename(client, fake_bus):
    _post_with_media(client, ["m1"], [_media_row("m1", filename="bild.jpg")])

    context = fake_bus.topic("raw_activities").published[0]["payload"]["activity"]["object"]["@context"]
    terms = next(entry for entry in context if isinstance(entry, dict))

    assert terms["profed"] == "https://profed.social/ns#"
    assert terms["filename"] == "profed:filename"


def test_a_status_without_media_federates_no_attachment(client, fake_bus):
    with patch("profed.components.api.c2s.v1.statuses.router.resolve_actor", AsyncMock(return_value=LOCAL_ACCOUNT)):
        client.post("/statuses", json={"status": "Hello Fediverse!"})

    assert "attachment" not in fake_bus.topic("raw_activities").published[0]["payload"]["activity"]["object"]


def test_more_media_than_allowed_is_refused(client, fake_bus):
    ids = [f"m{number}" for number in range(cfg["max_media_attachments"] + 1)]

    response = _post_with_media(client, ids, [_media_row(file_id) for file_id in ids])

    assert response.status_code == 422
    assert fake_bus.topic("raw_activities").published == []


def test_create_status_federates_the_sensitive_flag(client, fake_bus):
    with patch("profed.components.api.c2s.v1.statuses.router.resolve_actor", AsyncMock(return_value=LOCAL_ACCOUNT)):
        client.post("/statuses", json={"status": "hi", "sensitive": True})

    obj = fake_bus.topic("raw_activities").published[0]["payload"]["activity"]["object"]
    assert obj["sensitive"] is True


def test_a_content_warning_federates_as_sensitive(client, fake_bus):
    with patch("profed.components.api.c2s.v1.statuses.router.resolve_actor", AsyncMock(return_value=LOCAL_ACCOUNT)):
        client.post("/statuses", json={"status": "hi", "spoiler_text": "CW"})

    obj = fake_bus.topic("raw_activities").published[0]["payload"]["activity"]["object"]
    assert obj["sensitive"] is True


def test_an_ordinary_post_carries_no_sensitive_flag(client, fake_bus):
    with patch("profed.components.api.c2s.v1.statuses.router.resolve_actor", AsyncMock(return_value=LOCAL_ACCOUNT)):
        client.post("/statuses", json={"status": "hi"})

    obj = fake_bus.topic("raw_activities").published[0]["payload"]["activity"]["object"]
    assert "sensitive" not in obj


def test_the_note_declares_the_sensitive_term_in_its_context(client, fake_bus):
    with patch("profed.components.api.c2s.v1.statuses.router.resolve_actor", AsyncMock(return_value=LOCAL_ACCOUNT)):
        client.post("/statuses", json={"status": "hi", "sensitive": True})

    obj = fake_bus.topic("raw_activities").published[0]["payload"]["activity"]["object"]
    terms = next(entry for entry in obj["@context"] if isinstance(entry, dict))

    assert terms["sensitive"] == "https://www.w3.org/ns/activitystreams#sensitive"


@pytest.fixture
def acting_client(fake_bus, fake_media_storage):
    statuses_module.init({"status_max_characters": "5000"})
    app = FastAPI()
    app.include_router(statuses_module.router)
    app.dependency_overrides[current_user] = organization_claims
    app.dependency_overrides[current_user_optional] = organization_claims
    return TestClient(app)


def raw_payloads(fake_bus):
    return [message["payload"] for message in fake_bus.topic("raw_activities").published]


def recorded(fake_bus):
    return [(payload["username"], payload.get("person")) for payload in raw_payloads(fake_bus)]


def bookmarked(client, path):
    with _store_with_reacted(), _patched_accounts({}):
        return client.post(f"/statuses/424242/{path}")


def test_deleting_for_an_organization_records_the_person(acting_client, fake_bus):
    with _store_resolving_author(NOTE_URL):
        acting_client.delete("/statuses/424242")

    assert recorded(fake_bus) == [("o1", "alice")]


def test_deleting_for_oneself_records_nobody_else(client, fake_bus):
    with _store_resolving_author(NOTE_URL):
        client.delete("/statuses/424242")

    assert "person" not in raw_payloads(fake_bus)[0]


def test_a_favourite_for_an_organization_records_the_person(acting_client, fake_bus):
    _favourite(acting_client)

    assert recorded(fake_bus) == [("o1", "alice")]


def test_an_unfavourite_for_an_organization_records_the_person(acting_client, fake_bus):
    _unfavourite(acting_client, own_like())

    assert recorded(fake_bus) == [("o1", "alice")]


def test_a_reblog_for_an_organization_records_the_person(acting_client, fake_bus):
    _reblog(acting_client)

    assert recorded(fake_bus) == [("o1", "alice")]


def test_an_unreblog_for_an_organization_records_the_person(acting_client, fake_bus):
    _unreblog(acting_client, _announce_url())

    assert recorded(fake_bus) == [("o1", "alice")]


def test_a_favourite_for_oneself_records_nobody_else(client, fake_bus):
    _favourite(client)

    assert "person" not in raw_payloads(fake_bus)[0]


@pytest.mark.parametrize("path", ["bookmark", "unbookmark"])
def test_a_bookmark_for_an_organization_records_the_person(acting_client, fake_bus, path):
    bookmarked(acting_client, path)

    [mark] = fake_bus.topic("bookmarks").published
    assert (mark["payload"]["actor_url"], mark["payload"]["person"]) == ("https://example.com/actors/o1", "alice")


def test_a_bookmark_for_oneself_records_nobody_else(client, fake_bus):
    bookmarked(client, "bookmark")

    assert "person" not in fake_bus.topic("bookmarks").published[0]["payload"]


def boost_store():
    return patch("profed.components.api.c2s.shared.statuses.as_objects.storage",
                 AsyncMock(return_value=Mock(spec_set=as_objects._storage,
                                             get=AsyncMock(return_value=_boost_row()),
                                             own_reaction=AsyncMock(return_value=None),
                                             boost_of=AsyncMock(return_value=None),
                                             mastodon_ids_for=AsyncMock(return_value={}),
                                             reply_counts=AsyncMock(return_value={}),
                                             visible_among=AsyncMock(return_value=set()),
                                             boost_stats=AsyncMock(return_value={}),
                                             reaction_stats=AsyncMock(return_value={}),
                                             reaction_breakdown=AsyncMock(return_value={}),
                                             cards_for=AsyncMock(return_value={}))))


def through_a_boost(client, path):
    with boost_store(), _patched_accounts({BOB_URL: BOB, CAROL_URL: CAROL}):
        return client.post(f"/statuses/500/{path}").json()


def shown_on_both(answer, *keys):
    return [(answer[key], answer["reblog"][key]) for key in keys]


def test_a_favourite_through_a_boost_shows_on_both(client, fake_bus):
    answer = through_a_boost(client, "favourite")

    assert shown_on_both(answer, "favourited", "favourites_count") == [(True, True), (1, 1)]


def test_a_reblog_through_a_boost_shows_on_both(client, fake_bus):
    answer = through_a_boost(client, "reblog")

    assert shown_on_both(answer, "reblogged", "reblogs_count") == [(True, True), (1, 1)]


def test_a_bookmark_through_a_boost_shows_on_both(client, fake_bus):
    assert shown_on_both(through_a_boost(client, "bookmark"), "bookmarked") == [(True, True)]

