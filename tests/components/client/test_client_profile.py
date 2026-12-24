# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import re

import pytest
from unittest.mock import AsyncMock, Mock, patch
from profed.components.client import profile, templating


@pytest.fixture(autouse=True)
def standalone_env():
    from pathlib import Path
    env = templating.build_environment(Path(profile.__file__).parent / "templates", None)
    with patch.object(profile, "environment", lambda: env):
        yield


def _resp(status=200, json_data=None, following=None):
    r = Mock()
    r.status_code = status
    r.json = Mock(return_value=json_data)
    r.raise_for_status = Mock()
    r.text = ""
    r.headers = ({"Link": f'<https://test.local/api/v1/accounts/5/statuses?{following}>; rel="next"'}
                 if following else
                 {})
    return r


@pytest.mark.asyncio
async def test_relationship_returns_first_with_token():
    client = Mock(get=AsyncMock(return_value=_resp(200, [{"id": "5", "following": True, "requested": False}])))
    with patch.object(profile, "api_client", return_value=client):
        rel = await profile._relationship("5", "tok")
    assert rel["following"] is True
    assert client.get.call_args.kwargs["token"] == "tok"
    assert client.get.call_args.kwargs["params"] == {"id[]": "5"}


@pytest.mark.asyncio
async def test_relationship_empty_returns_none():
    client = Mock(get=AsyncMock(return_value=_resp(200, [])))
    with patch.object(profile, "api_client", return_value=client):
        assert await profile._relationship("5", "tok") is None


@pytest.mark.asyncio
async def test_relationship_error_returns_none():
    client = Mock(get=AsyncMock(return_value=_resp(500, None)))
    with patch.object(profile, "api_client", return_value=client):
        assert await profile._relationship("5", "tok") is None


def test_follow_button_following_renders_unfollow():
    html = profile.follow_button("bob@remote.example", {}, {"following": True, "requested": False})
    assert "Unfollow" in html
    assert "/@bob@remote.example/unfollow" in html


def test_follow_button_requested_renders_requested():
    html = profile.follow_button("bob@remote.example", {}, {"following": False, "requested": True})
    assert "Requested" in html
    assert "/unfollow" in html


def test_follow_button_none_renders_follow():
    html = profile.follow_button("bob@remote.example", {}, {"following": False, "requested": False})
    assert "Follow" in html
    assert "/@bob@remote.example/follow" in html


@pytest.mark.parametrize("relationship, action", [({"following": True}, "unfollow"),
                                                  ({"requested": True}, "unfollow"),
                                                  ({}, None)])
def test_an_account_that_moved_can_only_be_left(relationship, action):
    html = profile.follow_button("bob@remote.example", {"moved": {"acct": "bob@new.example"}}, relationship)

    assert re.findall(r'hx-post="/@bob@remote.example/(\w+)"', html) == ([action] if action else [])


@pytest.mark.asyncio
async def test_follow_action_posts_with_token_and_renders_button():
    client = Mock()
    client.get = AsyncMock(return_value=_resp(200, {"id": "5", "acct": "bob@remote.example"}))
    client.post = AsyncMock(return_value=_resp(200, {"following": False, "requested": True}))

    with patch.object(profile, "api_client", return_value=client):
        response = await profile._follow_action("bob@remote.example", "follow", "tok")

    assert client.post.call_args[0][0] == "/api/v1/accounts/5/follow"
    assert client.post.call_args.kwargs["token"] == "tok"
    assert b"Requested" in response.body


def test_viewing_other_true_for_different_acct():
    assert profile._viewing_other({"acct": "bob@remote.example"}, {"acct": "alice@example.com", "token": "t"}) is True


def test_viewing_other_false_for_self():
    assert profile._viewing_other({"acct": "alice@example.com"}, {"acct": "alice@example.com", "token": "t"}) is False


def test_viewing_other_false_when_not_logged_in():
    assert profile._viewing_other({"acct": "bob@remote.example"}, None) is False


@pytest.mark.asyncio
async def test_account_statuses_sends_the_viewers_token():
    client = Mock(get=AsyncMock(return_value=_resp(200, [])))
    with patch.object(profile, "api_client", return_value=client):
        await profile._account_statuses("5", "tok")

    assert client.get.call_args.kwargs["token"] == "tok"


@pytest.mark.asyncio
async def test_account_statuses_sends_no_token_without_a_session():
    client = Mock(get=AsyncMock(return_value=_resp(200, [])))
    with patch.object(profile, "api_client", return_value=client):
        await profile._account_statuses("5")

    assert client.get.call_args.kwargs["token"] is None


@pytest.mark.asyncio
async def test_the_profile_page_reads_the_statuses_as_the_logged_in_viewer():
    statuses = AsyncMock(return_value=([], None))
    with patch.object(profile, "_account_from_handle", AsyncMock(return_value={"id": "5", "acct": "bob@remote"})), \
         patch.object(profile, "current_user_optional", AsyncMock(return_value={"token": "tok", "acct": "me@local"})), \
         patch.object(profile, "_relationship", AsyncMock(return_value=None)), \
         patch.object(profile, "page_context", AsyncMock(return_value={})), \
         patch.object(profile,
                      "environment",
                      Mock(return_value=Mock(get_template=Mock(return_value=Mock(render=Mock(return_value="")))))), \
         patch.object(profile, "_account_page", statuses):
        await profile.profile(Mock(), "bob@remote")

    assert statuses.await_args.args == ("5", profile.FIRST_PAGE, "tok")


@pytest.mark.asyncio
async def test_the_profile_page_reads_the_statuses_anonymously_without_a_session():
    statuses = AsyncMock(return_value=([], None))
    with patch.object(profile, "_account_from_handle", AsyncMock(return_value={"id": "5", "acct": "bob@remote"})), \
         patch.object(profile, "current_user_optional", AsyncMock(return_value=None)), \
         patch.object(profile, "page_context", AsyncMock(return_value={})), \
         patch.object(profile,
                      "environment",
                      Mock(return_value=Mock(get_template=Mock(return_value=Mock(render=Mock(return_value="")))))), \
         patch.object(profile, "_account_page", statuses):
        await profile.profile(Mock(), "bob@remote")

    assert statuses.await_args.args == ("5", profile.FIRST_PAGE, None)


@pytest.mark.asyncio
async def test_the_profile_offers_to_load_more_when_another_page_follows():
    page = AsyncMock(return_value=([{"id": "1"}], "limit=20&max_id=400"))
    rendered = Mock(render=Mock(return_value=""))

    with patch.object(profile, "_account_from_handle", AsyncMock(return_value={"id": "5", "acct": "bob@remote"})), \
         patch.object(profile, "current_user_optional", AsyncMock(return_value=None)), \
         patch.object(profile, "page_context", AsyncMock(return_value={})), \
         patch.object(profile, "environment", Mock(return_value=Mock(get_template=Mock(return_value=rendered)))), \
         patch.object(profile, "_account_page", page):
        await profile.profile(Mock(), "bob@remote")

    assert rendered.render.call_args.kwargs["following"] == "limit=20&max_id=400"
    assert rendered.render.call_args.kwargs["more_url"] == "/@bob@remote/more"


@pytest.mark.asyncio
async def test_more_hands_the_query_back_unchanged():
    page = AsyncMock(return_value=([], None))

    with patch.object(profile, "_account_from_handle", AsyncMock(return_value={"id": "5", "acct": "bob@remote"})), \
         patch.object(profile, "current_user_optional", AsyncMock(return_value=None)), \
         patch.object(profile, "page_context", AsyncMock(return_value={})), \
         patch.object(profile, "environment",
                      Mock(return_value=Mock(get_template=Mock(return_value=Mock(render=Mock(return_value="")))))), \
         patch.object(profile, "_account_page", page):
        await profile.more(Mock(), "bob@remote", following="limit=20&max_id=400")

    assert page.await_args.args == ("5", "limit=20&max_id=400", None)


@pytest.mark.asyncio
async def test_more_renders_only_the_entries():
    page = AsyncMock(return_value=([], None))
    environment = Mock(return_value=Mock(get_template=Mock(return_value=Mock(render=Mock(return_value="")))))

    with patch.object(profile, "_account_from_handle", AsyncMock(return_value={"id": "5", "acct": "bob@remote"})), \
         patch.object(profile, "current_user_optional", AsyncMock(return_value=None)), \
         patch.object(profile, "page_context", AsyncMock(return_value={})), \
         patch.object(profile, "environment", environment), \
         patch.object(profile, "_account_page", page):
        await profile.more(Mock(), "bob@remote")

    assert environment().get_template.call_args.args == ("profile_page.html",)


def lists(status=200):
    def answered(path, **kwargs):
        return _resp(status, {"/api/profed/countries": [{"code": "CH", "name": "Switzerland"}],
                              "/api/profed/languages": [{"code": "de", "name": "German"}]}[path])

    return Mock(get=AsyncMock(side_effect=answered))


def organization_account():
    return {"id": "7",
            "acct": "acme",
            "username": "acme",
            "display_name": "ACME",
            "url": "https://test.local/@acme",
            "organization": {"size": "11-50", "languages": ["de"]}}


async def shown_with(account, api):
    rendered = Mock(render=Mock(return_value=""))

    with patch.object(profile, "_account_from_handle", AsyncMock(return_value=account)), \
         patch.object(profile, "current_user_optional", AsyncMock(return_value=None)), \
         patch.object(profile, "page_context", AsyncMock(return_value={})), \
         patch.object(profile, "environment", Mock(return_value=Mock(get_template=Mock(return_value=rendered)))), \
         patch.object(profile, "_account_page", AsyncMock(return_value=([], None))), \
         patch.object(profile, "api_client", return_value=api):
        await profile.profile(Mock(), account["acct"])

    return rendered.render.call_args.kwargs


@pytest.mark.asyncio
async def test_an_organization_page_names_countries_and_languages():
    labels = (await shown_with(organization_account(), lists()))["labels"]

    assert (labels["countries"], labels["languages"]) == ({"CH": "Switzerland"}, {"de": "German"})


@pytest.mark.asyncio
async def test_an_organization_page_names_sizes_and_kinds():
    labels = (await shown_with(organization_account(), lists()))["labels"]

    assert (labels["sizes"]["11-50"], labels["kinds"]["nonprofit"]) == ("11–50 employees", "Nonprofit")


@pytest.mark.asyncio
async def test_unavailable_lists_leave_the_codes():
    labels = (await shown_with(organization_account(), lists(503)))["labels"]

    assert (labels["countries"], labels["languages"]) == ({}, {})


@pytest.mark.asyncio
async def test_a_person_page_asks_for_no_lists():
    api = lists()

    await shown_with({"id": "5", "acct": "bob@remote"}, api)

    assert api.get.await_count == 0


@pytest.mark.asyncio
async def test_the_page_describes_its_account():
    assert (await shown_with(organization_account(), lists()))["linked"]["@type"] == "Organization"

