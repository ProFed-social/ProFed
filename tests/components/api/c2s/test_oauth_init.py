# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from unittest.mock import AsyncMock
import pytest
from profed.components.api.c2s import oauth


class Startup:
    def __init__(self):
        self.tasks = []
        self.key_value_store = AsyncMock()
        self.provider = AsyncMock()
        self.tokens = AsyncMock()

    def start(self, coroutine, name=None):
        coroutine.close()
        self.tasks.append(name)
        return name


@pytest.fixture
def startup(monkeypatch):
    watched = Startup()
    monkeypatch.setattr(oauth.asyncio, "create_task", watched.start)
    monkeypatch.setattr(oauth.projection, "apps_rebuild", AsyncMock())
    monkeypatch.setattr(oauth.projection, "codes_rebuild", AsyncMock())
    monkeypatch.setattr(oauth.projection, "tokens_rebuild", watched.tokens)
    monkeypatch.setattr(oauth.provider, "rebuild", watched.provider)
    monkeypatch.setattr(oauth, "init_key_value_store", watched.key_value_store)
    return watched


async def test_the_login_starts_the_key_value_store_for_its_pending_states(startup):
    await oauth.init({})

    startup.key_value_store.assert_awaited_once_with()


async def test_the_login_rebuilds_and_follows_what_the_identity_provider_published(startup):
    await oauth.init({})

    startup.provider.assert_awaited_once_with()
    assert "c2s_oauth_provider" in startup.tasks


async def test_the_login_leaves_the_tokens_to_their_own_start(startup):
    running = await oauth.init({})

    startup.tokens.assert_not_awaited()
    assert sorted(startup.tasks) == ["c2s_oauth_apps", "c2s_oauth_codes", "c2s_oauth_provider"]
    assert set(running) == set(startup.tasks)


async def test_the_tokens_rebuild_and_follow_their_topic(startup):
    running = await oauth.init_tokens()

    startup.tokens.assert_awaited_once_with()
    assert [running] == startup.tasks == ["c2s_oauth_tokens"]

