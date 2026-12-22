# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest
from unittest.mock import AsyncMock, Mock, patch
from fastapi import FastAPI
from starlette.routing import Match
from fastapi.testclient import TestClient
from profed.identity import actor_url_from_username
from profed.models.mastodon import Status, placeholder_account
from profed.components.api.c2s.shared.auth import current_user
from profed.components.api.c2s.v1 import pleroma as pleroma_module


CLAIMS = {"preferred_username": "alice", "sub": "alice"}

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


@pytest.fixture
def client(fake_bus):
    app = FastAPI()
    app.include_router(pleroma_module.router)
    app.dependency_overrides[current_user] = lambda: CLAIMS
    return TestClient(app)


def _status_with(reactions):
    return Status(id="424242",
                  uri=BOOSTED["content"]["url"],
                  created_at="2026-01-01T00:00:00.000Z",
                  account=placeholder_account(BOOSTED["content"]["actor"]),
                  content="<p>hello</p>",
                  favourites_count=sum(entry["count"] for entry in reactions),
                  favourited=any(entry["me"] for entry in reactions),
                  pleroma={"emoji_reactions": reactions})


def _like_url():
    return f"{actor_url_from_username('alice')}#like/7"


def _store(reaction_of=None):
    return patch("profed.components.api.c2s.shared.statuses.as_objects.storage",
                 AsyncMock(return_value=Mock(get=AsyncMock(return_value=BOOSTED),
                                             mastodon_ids_for=AsyncMock(return_value={}),
                                             own_reaction=AsyncMock(return_value=reaction_of),
                                             reply_counts=AsyncMock(return_value={}),
                                             visible_among=AsyncMock(return_value=set()),
                                             boost_stats=AsyncMock(return_value={}),
                                             reaction_stats=AsyncMock(return_value={}),
                                             reaction_breakdown=AsyncMock(return_value={}),
                                             cards_for=AsyncMock(return_value={}))))


def _formats(verb=None):
    return patch("profed.components.api.c2s.v1.pleroma.router.reaction_formats",
                 AsyncMock(return_value=Mock(verb_of=AsyncMock(return_value=verb))))


def _understanding(supported=False):
    return patch("profed.components.api.c2s.v1.pleroma.router.understands_reactions", AsyncMock(return_value=supported))


def _own(emoji):
    return {"reaction_url": _like_url(), "emoji": emoji}


def _react(client, emoji, reaction_of=None, supported=False, verb=None):
    with _store(reaction_of), _understanding(supported), _formats(verb), \
         patch("profed.components.api.c2s.shared.statuses.service.cached_multiple", AsyncMock(return_value={})):
        return client.put(f"/pleroma/statuses/424242/reactions/{emoji}")


def _unreact(client, emoji, reaction_of, verb=None):
    with _store(reaction_of), _understanding(), _formats(verb), \
         patch("profed.components.api.c2s.shared.statuses.service.cached_multiple", AsyncMock(return_value={})):
        return client.delete(f"/pleroma/statuses/424242/reactions/{emoji}")


def test_a_reaction_publishes_a_like_carrying_the_emoji(client, fake_bus):
    _react(client, "🎉")

    activity = fake_bus.topic("raw_activities").published[0]["payload"]["activity"]
    assert activity["content"] == "🎉"
    assert activity["_misskey_reaction"] == "🎉"


def test_a_reaction_is_published_as_a_like_addressed_to_the_author(client, fake_bus):
    _react(client, "🎉")

    published = fake_bus.topic("raw_activities").published
    assert [message["event_type"] for message in published] == ["Like"]
    assert published[0]["payload"]["activity"]["to"] == [BOOSTED["content"]["actor"]]


def test_a_second_reaction_publishes_nothing(client, fake_bus):
    _react(client, "🎉", reaction_of=_own("🎉"))

    assert fake_bus.topic("raw_activities").published == []


def test_a_reaction_reports_the_status_as_favourited(client, fake_bus):
    assert _react(client, "🎉").json()["favourited"] is True


def test_removing_a_reaction_undoes_the_recorded_like(client, fake_bus):
    _unreact(client, "🎉", reaction_of=_own("🎉"))

    assert fake_bus.topic("raw_activities").published[0]["payload"]["activity"]["object"]["id"] == _like_url()


def test_removing_a_reaction_ignores_the_emoji_in_the_path(client, fake_bus):
    _unreact(client, "🐶", reaction_of=_own("🎉"))

    assert fake_bus.topic("raw_activities").published[0]["payload"]["activity"]["object"]["id"] == _like_url()


def test_removing_a_reaction_that_is_not_recorded_publishes_nothing(client, fake_bus):
    _unreact(client, "🎉", reaction_of=None)

    assert fake_bus.topic("raw_activities").published == []


def test_removing_a_reaction_reports_the_status_as_not_favourited(client, fake_bus):
    assert _unreact(client, "🎉", reaction_of=_own("🎉")).json()["favourited"] is False


def test_a_reaction_to_a_supporting_host_goes_out_as_an_emoji_react(client, fake_bus):
    _react(client, "🎉", supported=True)

    published = fake_bus.topic("raw_activities").published[0]
    assert published["event_type"] == "EmojiReact"
    assert published["payload"]["activity"]["content"] == "🎉"
    assert "_misskey_reaction" not in published["payload"]["activity"]


def test_an_emoji_react_is_addressed_to_the_author(client, fake_bus):
    _react(client, "🎉", supported=True)

    assert fake_bus.topic("raw_activities").published[0]["payload"]["activity"]["to"] == \
        [BOOSTED["content"]["actor"]]


def test_a_reaction_to_an_unknown_host_keeps_the_degraded_like(client, fake_bus):
    _react(client, "🎉", supported=False)

    published = fake_bus.topic("raw_activities").published[0]
    assert published["event_type"] == "Like"
    assert published["payload"]["activity"]["_misskey_reaction"] == "🎉"


def test_an_undo_takes_the_form_of_the_reaction_it_undoes(client, fake_bus):
    _unreact(client, "🎉", reaction_of=_own("🎉"), verb="EmojiReact")

    undone = fake_bus.topic("raw_activities").published[0]["payload"]["activity"]["object"]
    assert undone["type"] == "EmojiReact"
    assert undone["id"] == _like_url()
    assert undone["content"] == "🎉"


def test_an_undo_of_an_unremembered_reaction_falls_back_to_a_like(client, fake_bus):
    _unreact(client, "🎉", reaction_of=_own("🎉"), verb=None)

    assert fake_bus.topic("raw_activities").published[0]["payload"]["activity"]["object"]["type"] == "Like"


def test_changing_to_another_emoji_undoes_in_the_remembered_form(client, fake_bus):
    _react(client, "🐶", reaction_of=_own("🎉"), supported=True, verb="EmojiReact")

    published = fake_bus.topic("raw_activities").published
    assert published[0]["payload"]["activity"]["object"]["type"] == "EmojiReact"
    assert published[1]["event_type"] == "EmojiReact"


def test_a_reaction_that_is_not_an_emoji_is_refused(client, fake_bus):
    assert _react(client, "thumbs%20up").status_code == 400
    assert fake_bus.topic("raw_activities").published == []


def test_a_reaction_with_two_emojis_is_refused(client, fake_bus):
    assert _react(client, "\U0001F389\U0001F389").status_code == 400


def test_taking_back_something_that_is_not_an_emoji_is_refused(client, fake_bus):
    assert _unreact(client, "nonsense", reaction_of=_own("\U0001F389")).status_code == 400
    assert fake_bus.topic("raw_activities").published == []


def _handles(deactivate, method, path):
    from profed.components.api.c2s import v1

    pleroma_module.init({})
    app = FastAPI()
    v1.mount_routers(app, deactivate)
    scope = {"type": "http", "method": method, "path": path, "path_params": {}, "root_path": "", "headers": []}
    return any(route.matches(scope)[0] != Match.NONE for route in app.routes)


def test_the_reaction_routes_are_mounted_under_the_api():
    assert _handles([], "PUT", "/v1/pleroma/statuses/42/reactions/x") is True
    assert _handles([], "DELETE", "/v1/pleroma/statuses/42/reactions/x") is True


def test_the_reaction_routes_can_be_deactivated():
    assert _handles(["pleroma"], "PUT", "/v1/pleroma/statuses/42/reactions/x") is False


def test_a_reaction_shows_the_chosen_emoji_before_the_projection_catches_up(client, fake_bus):
    reactions = _react(client, "🎉").json()["pleroma"]["emoji_reactions"]

    assert reactions == [{"name": "🎉", "count": 1, "me": True}]


def test_a_reaction_joins_an_existing_bucket(client, fake_bus):
    with patch("profed.components.api.c2s.shared.statuses.service.make_statuses",
               AsyncMock(return_value=[_status_with([{"name": "🎉", "count": 2, "me": False}])])):
        reactions = _react(client, "🎉").json()["pleroma"]["emoji_reactions"]

    assert reactions == [{"name": "🎉", "count": 3, "me": True}]


def test_removing_a_reaction_takes_the_emoji_away_again(client, fake_bus):
    with patch("profed.components.api.c2s.shared.statuses.service.make_statuses",
               AsyncMock(return_value=[_status_with([{"name": "🎉", "count": 1, "me": True}])])):
        reactions = _unreact(client, "🎉", reaction_of=_own("🎉")).json()["pleroma"]["emoji_reactions"]

    assert reactions == []


def test_removing_a_reaction_leaves_the_reactions_of_others(client, fake_bus):
    with patch("profed.components.api.c2s.shared.statuses.service.make_statuses",
               AsyncMock(return_value=[_status_with([{"name": "🎉", "count": 2, "me": True},
                                                     {"name": "🐶", "count": 1, "me": False}])])):
        reactions = _unreact(client, "🎉", reaction_of=_own("🎉")).json()["pleroma"]["emoji_reactions"]

    assert reactions == [{"name": "🎉", "count": 1, "me": False}, {"name": "🐶", "count": 1, "me": False}]


def test_the_undo_is_addressed_to_the_author(client, fake_bus):
    _unreact(client, "🎉", reaction_of=_own("🎉"))

    assert fake_bus.topic("raw_activities").published[0]["payload"]["activity"]["to"] == [BOOSTED["content"]["actor"]]


def test_choosing_another_emoji_undoes_the_old_reaction_and_sets_the_new_one(client, fake_bus):
    _react(client, "🐶", reaction_of=_own("🎉"))

    published = fake_bus.topic("raw_activities").published
    assert [message["event_type"] for message in published] == ["Undo", "Like"]
    assert published[0]["payload"]["activity"]["object"]["id"] == _like_url()
    assert published[1]["payload"]["activity"]["content"] == "🐶"


def test_choosing_another_emoji_replaces_it_in_the_breakdown(client, fake_bus):
    with patch("profed.components.api.c2s.shared.statuses.service.make_statuses",
               AsyncMock(return_value=[_status_with([{"name": "🎉", "count": 1, "me": True}])])):
        reactions = _react(client, "🐶", reaction_of=_own("🎉")).json()["pleroma"]["emoji_reactions"]

    assert reactions == [{"name": "🐶", "count": 1, "me": True}]


def organization_claims():
    return {"preferred_username": "amce_", "sub": "amce_", "person": "alice", "organization": "o1"}


@pytest.fixture
def acting_client(fake_bus):
    app = FastAPI()
    app.include_router(pleroma_module.router)
    app.dependency_overrides[current_user] = organization_claims
    return TestClient(app)


def recorded(fake_bus):
    return [(message["event_type"], message["payload"]["username"], message["payload"].get("person"))
            for message in fake_bus.topic("raw_activities").published]


def test_a_reaction_for_an_organization_records_the_person(acting_client, fake_bus):
    _react(acting_client, "🎉", supported=True)

    assert recorded(fake_bus) == [("EmojiReact", "amce_", "alice")]


def test_a_degraded_reaction_for_an_organization_records_the_person(acting_client, fake_bus):
    _react(acting_client, "🎉")

    assert recorded(fake_bus) == [("Like", "amce_", "alice")]


def test_changing_the_reaction_for_an_organization_records_the_person_twice(acting_client, fake_bus):
    _react(acting_client, "🐶", reaction_of=_own("🎉"))

    assert recorded(fake_bus) == [("Undo", "amce_", "alice"), ("Like", "amce_", "alice")]


def test_taking_a_reaction_back_for_an_organization_records_the_person(acting_client, fake_bus):
    _unreact(acting_client, "🎉", reaction_of=_own("🎉"))

    assert recorded(fake_bus) == [("Undo", "amce_", "alice")]


def test_a_reaction_for_oneself_records_nobody_else(client, fake_bus):
    _react(client, "🎉")

    assert recorded(fake_bus) == [("Like", "alice", None)]


def boost_of_bob() -> dict:
    return {"visible": True,
            "mastodon_id": 500,
            "url": "https://remote.example/users/carol/announce/1",
            "actor_url": "https://remote.example/users/carol",
            "kind": "announce",
            "status": {"id": "500",
                       "created_at": "2026-01-02T00:00:00+00:00",
                       "uri": "https://remote.example/users/carol/announce/1",
                       "url": "https://remote.example/users/carol/announce/1",
                       "content": "",
                       "reblog": None,
                       "mentions": [],
                       "tags": []},
            "content": BOOSTED["content"]}


def reacted_through_a_boost(client):
    with patch("profed.components.api.c2s.shared.statuses.as_objects.storage",
               AsyncMock(return_value=Mock(get=AsyncMock(return_value=boost_of_bob()),
                                           mastodon_ids_for=AsyncMock(return_value={}),
                                           own_reaction=AsyncMock(return_value=None),
                                           reply_counts=AsyncMock(return_value={}),
                                           visible_among=AsyncMock(return_value=set()),
                                           boost_stats=AsyncMock(return_value={}),
                                           reaction_stats=AsyncMock(return_value={}),
                                           reaction_breakdown=AsyncMock(return_value={}),
                                           cards_for=AsyncMock(return_value={})))), \
         _understanding(), \
         _formats(), \
         patch("profed.components.api.c2s.shared.statuses.service.cached_multiple", AsyncMock(return_value={})):
        return client.put("/pleroma/statuses/500/reactions/🎉").json()


def test_a_reaction_through_a_boost_lands_on_the_boosted_post(client, fake_bus):
    answer = reacted_through_a_boost(client)

    assert answer["reblog"]["pleroma"]["emoji_reactions"] == [{"name": "🎉", "count": 1, "me": True}]
    assert (answer["favourited"], answer["reblog"]["favourited"]) == (True, True)

