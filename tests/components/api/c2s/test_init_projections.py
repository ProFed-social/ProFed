# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from unittest.mock import AsyncMock, Mock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from profed.components.api import c2s
from profed.components.api.c2s.profed.organizations import start


def recorded_initializers(monkeypatch):
    awaited = []

    def fake_initializer(projection, handle_events, name):
        async def init(config):
            awaited.append(name)
            return name
        return init

    monkeypatch.setattr(c2s, "_projection_initializer", fake_initializer)

    def started(name, result):
        awaited.append(name)
        return result

    monkeypatch.setattr(c2s.statuses_compressor, "start", lambda config: "compressor")
    monkeypatch.setattr(c2s.statuses_sweeper, "start", lambda config: "sweeper")
    monkeypatch.setattr(c2s, "init_media_storage", AsyncMock())
    monkeypatch.setattr(c2s.oauth, "init", AsyncMock(side_effect=lambda config: started("c2s_oauth", ["login"])))
    monkeypatch.setattr(c2s.oauth, "init_tokens", AsyncMock(side_effect=lambda: started("c2s_oauth_tokens", "tokens")))
    monkeypatch.setattr(c2s.v1, "init", AsyncMock(return_value=["v1"]))
    monkeypatch.setattr(c2s.v2, "init", AsyncMock())
    monkeypatch.setattr(start, "established", AsyncMock(side_effect=lambda: awaited.append("moderation")))

    return awaited


async def test_timelines_only_node_initializes_known_accounts_projection(monkeypatch):
    awaited = recorded_initializers(monkeypatch)
    await c2s.init({}, ["v1_search", "v1_accounts", "v2_search", "v1_media", "v2_media", "oauth"])

    assert "c2s_known_accounts" in awaited


async def test_known_accounts_projection_skipped_when_no_reader_is_active(monkeypatch):
    awaited = recorded_initializers(monkeypatch)
    await c2s.init({}, ["v1_search",
                        "v1_accounts",
                        "v1_statuses",
                        "v1_pleroma",
                        "profed_reactions",
                        "v1_timelines",
                        "v2_search",
                        "v1_media",
                        "v2_media",
                        "oauth"])

    assert "c2s_known_accounts" not in awaited


async def test_the_reaction_history_alone_still_gets_its_projections(monkeypatch):
    awaited = recorded_initializers(monkeypatch)
    await c2s.init({}, ["v1_search",
                        "v1_accounts",
                        "v1_statuses",
                        "v1_pleroma",
                        "v1_timelines",
                        "v2_search",
                        "v1_media",
                        "v2_media",
                        "oauth",
                        "profed_timeline",
                        "profed_media"])

    assert "c2s_known_accounts" in awaited
    assert "c2s_statuses" in awaited


async def test_the_accounts_router_brings_the_known_servers_projection(monkeypatch):
    awaited = recorded_initializers(monkeypatch)
    await c2s.init({}, ["v1_search", "v1_pleroma", "v2_search", "v1_media", "v2_media", "oauth"])

    assert "c2s_known_servers" in awaited


async def test_the_accounts_router_brings_the_follows_projection(monkeypatch):
    awaited = recorded_initializers(monkeypatch)
    await c2s.init({}, ["v1_search", "v2_search", "v1_media", "v2_media", "oauth"])

    assert "c2s_follows" in awaited


async def test_without_the_accounts_router_there_is_no_follows_projection(monkeypatch):
    awaited = recorded_initializers(monkeypatch)
    await c2s.init({}, ["v1_accounts", "v1_media", "v2_media", "oauth"])

    assert "c2s_follows" not in awaited


async def test_the_accounts_router_brings_the_actors_projection(monkeypatch):
    awaited = recorded_initializers(monkeypatch)
    await c2s.init({}, ["v1_search", "v2_search", "v1_media", "v2_media", "oauth"])

    assert "c2s_actor" in awaited


async def test_a_node_without_the_login_still_knows_the_tokens(monkeypatch):
    awaited = recorded_initializers(monkeypatch)
    await c2s.init({}, ["oauth"])

    assert "c2s_oauth_tokens" in awaited
    assert "c2s_oauth" not in awaited


async def test_a_node_with_the_login_knows_the_tokens_too(monkeypatch):
    awaited = recorded_initializers(monkeypatch)
    await c2s.init({}, [])

    assert {"c2s_oauth_tokens", "c2s_oauth"} <= set(awaited)


async def test_the_initializer_hands_the_config_to_the_projection(monkeypatch):
    projection = Mock(init=AsyncMock(), rebuild=AsyncMock())
    monkeypatch.setattr(c2s.asyncio, "create_task", lambda coro, name=None: coro.close())

    await c2s._projection_initializer(projection, AsyncMock(), "probe")({"host": "db"})

    projection.init.assert_awaited_once_with({"host": "db"})


async def test_the_initializer_prepares_the_projection_before_rebuilding_it(monkeypatch):
    order = []
    projection = Mock(init=AsyncMock(side_effect=lambda c: order.append("init")),
                      rebuild=AsyncMock(side_effect=lambda: order.append("rebuild")))
    monkeypatch.setattr(c2s.asyncio, "create_task", lambda coro, name=None: coro.close())

    await c2s._projection_initializer(projection, AsyncMock(), "probe")({})

    assert order == ["init", "rebuild"]


def everything_but(*kept) -> list:
    return [name
            for name in ["v1_search",
                         "v1_accounts",
                         "v1_statuses",
                         "v1_pleroma",
                         "v1_timelines",
                         "v1_lists",
                         "v1_media",
                         "v2_search",
                         "v2_media",
                         "profed_reactions",
                         "profed_timeline",
                         "profed_organizations",
                         "profed_media",
                         "friendica_photos",
                         "oauth"]
            if name not in kept]


async def test_the_organizations_router_brings_its_projection_and_the_actors(monkeypatch):
    awaited = recorded_initializers(monkeypatch)
    await c2s.init({}, everything_but("profed_organizations"))

    assert {"c2s_organizations", "c2s_actor"} <= set(awaited)
    assert "c2s_follows" not in awaited


async def test_the_organizations_are_known_wherever_a_token_is_checked(monkeypatch):
    awaited = recorded_initializers(monkeypatch)
    await c2s.init({}, everything_but("v1_timelines"))

    assert awaited.index("c2s_oauth_tokens") < awaited.index("c2s_organizations")
    assert "c2s_actor" not in awaited


async def test_the_sign_in_brings_the_actors_for_its_choice(monkeypatch):
    awaited = recorded_initializers(monkeypatch)
    await c2s.init({}, everything_but("oauth"))

    assert "c2s_actor" in awaited
    assert "moderation" not in awaited


async def test_the_moderation_is_set_up_after_the_organizations_are_known(monkeypatch):
    awaited = recorded_initializers(monkeypatch)
    await c2s.init({}, everything_but("profed_organizations"))

    assert awaited[-1] == "moderation"
    assert awaited.index("c2s_organizations") < awaited.index("moderation")
    assert awaited.index("c2s_actor") < awaited.index("moderation")


async def test_without_the_organizations_router_there_is_no_moderation(monkeypatch):
    awaited = recorded_initializers(monkeypatch)
    await c2s.init({}, everything_but("v1_accounts"))

    assert "moderation" not in awaited


async def test_whoever_starts_the_projections_gets_hold_of_all_of_them(monkeypatch):
    awaited = recorded_initializers(monkeypatch)
    running = await c2s.init({}, [])

    assert set(running) == ({name for name in awaited if name.startswith("c2s_") and "oauth" not in name} |
                            {"compressor", "sweeper", "tokens", "login", "v1"})


async def test_without_the_login_nobody_waits_for_it(monkeypatch):
    recorded_initializers(monkeypatch)

    assert "login" not in await c2s.init({}, ["oauth"])


async def test_the_initializer_hands_out_the_task_that_follows_the_topic():
    projection = Mock(init=AsyncMock(), rebuild=AsyncMock())

    task = await c2s._projection_initializer(projection, AsyncMock(return_value="done"), "probe")({})

    assert (task.get_name(), await task) == ("probe", "done")


async def test_the_media_hand_out_their_task_as_well(monkeypatch):
    monkeypatch.setattr(c2s, "init_media_storage", AsyncMock())
    projection = Mock(init=AsyncMock(), rebuild=AsyncMock())

    task = await c2s._media_projection_initializer(projection, AsyncMock(return_value="done"))({})

    assert (task.get_name(), await task) == ("c2s_media", "done")


@pytest.mark.parametrize("router", ["v1_media", "friendica_photos", "profed_media"])
async def test_who_deletes_files_knows_what_shows_them(monkeypatch, router):
    awaited = recorded_initializers(monkeypatch)
    await c2s.init({}, everything_but(router))

    assert {"c2s_media", "c2s_statuses", "c2s_actor"} <= set(awaited)


async def test_a_post_can_be_deleted_with_its_files_without_the_upload(monkeypatch):
    awaited = recorded_initializers(monkeypatch)
    await c2s.init({}, everything_but("v1_statuses"))

    assert "c2s_media" in awaited


@pytest.mark.parametrize("deactivate, status_code", [([], 401), (["friendica_photos"], 404), (["profed_media"], 401)])
def test_the_friendica_routers_can_be_left_out(deactivate, status_code):
    app = FastAPI()
    c2s.mount_routers(app, deactivate)

    assert TestClient(app).get("/api/friendica/photoalbums").status_code == status_code


async def test_what_is_left_out_is_not_prepared_either(monkeypatch):
    recorded_initializers(monkeypatch)
    prepared = AsyncMock()
    monkeypatch.setattr(c2s.friendica, "init", prepared)
    await c2s.init({"a": 1}, ["friendica_photos", "profed_media"])

    prepared.assert_awaited_once_with({"a": 1}, ["photos"])

