# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest
import re
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock
from profed.components.me_links.storage import MeLinksStorage


@pytest.fixture
def conn():
    return MagicMock(execute=AsyncMock(), fetch=AsyncMock(return_value=[]))


@pytest.fixture
def store(conn):
    return MeLinksStorage(MagicMock(acquire=MagicMock(return_value=MagicMock(__aenter__=AsyncMock(return_value=conn),
                                                                             __aexit__=AsyncMock(return_value=False)))))


def said(call):
    return re.sub(r"\s+", " ", call.await_args.args[0]).strip(), call.await_args.args[1:]


async def test_a_page_belongs_to_whom_it_belonged_last(store, conn):
    await store.remember_profile("https://p.test/actors/4f2a_", "https://p.test/@amce_")

    sql, values = said(conn.execute)
    assert "(profile_url, actor_url) VALUES ($1, $2) ON CONFLICT (profile_url) DO UPDATE" in sql
    assert "SET actor_url = EXCLUDED.actor_url" in sql
    assert values == ("https://p.test/@amce_", "https://p.test/actors/4f2a_")


async def test_the_pages_go_with_the_actor(store, conn):
    await store.forget_profiles("https://p.test/actors/4f2a_")

    assert said(conn.execute) == ("DELETE FROM me_links.profile WHERE actor_url = $1", ("https://p.test/actors/4f2a_",))


async def test_all_pages_of_an_actor_are_known(store, conn):
    conn.fetch.return_value = [{"profile_url": "https://p.test/@amce_"}, {"profile_url": "https://p.test/@acme_"}]

    assert await store.profiles_of("https://p.test/actors/4f2a_") == ["https://p.test/@amce_", "https://p.test/@acme_"]
    assert said(conn.fetch) == ("SELECT profile_url FROM me_links.profile WHERE actor_url = $1",
                                ("https://p.test/actors/4f2a_",))


async def test_a_former_page_still_stands_for_the_links_of_its_actor(store, conn):
    conn.fetch.return_value = [{"link_url": "https://amce.example/"}]

    assert await store.links_from_profile("https://p.test/@amce_") == ["https://amce.example/"]
    assert said(conn.fetch) == ("SELECT link_url FROM me_links.link WHERE profile_url = $1 OR "
                                "actor_url IN (SELECT actor_url FROM me_links.profile WHERE profile_url = $1)",
                                ("https://p.test/@amce_",))


async def test_a_link_carries_the_name_its_claims_go_by(store, conn):
    await store.replace_links("https://p.test/users/alice", "https://p.test/@alice", ["https://a.test/"])

    sql, values = said(conn.execute)
    assert "INSERT INTO me_links.link (link_id, actor_url, profile_url, link_url) VALUES ($1, $2, $3, $4)" in sql
    assert values == ("https://p.test/users/alice|https://a.test/",
                      "https://p.test/users/alice",
                      "https://p.test/@alice",
                      "https://a.test/")


async def test_the_links_of_all_actors_are_what_is_looked_at(store, conn):
    conn.fetch.return_value = [{"object_id": "https://p.test/users/alice|https://a.test/"}]

    assert await store.due(datetime.now(timezone.utc),
                           timedelta(minutes=5)) == ["https://p.test/users/alice|https://a.test/"]
    assert "FROM me_links.link AS s LEFT JOIN me_links.claim AS c ON c.object_id = s.link_id" in said(conn.fetch)[0]

