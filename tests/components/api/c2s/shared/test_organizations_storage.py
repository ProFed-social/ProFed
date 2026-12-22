# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import re
from unittest.mock import AsyncMock, MagicMock

import pytest

from profed.components.api.c2s.shared.organizations import storage as module


@pytest.fixture
def conn():
    connection = MagicMock()
    connection.execute = AsyncMock()
    connection.fetch = AsyncMock(return_value=[])
    connection.fetchrow = AsyncMock(return_value=None)
    return connection


@pytest.fixture
async def store(conn, monkeypatch):
    pool = MagicMock()
    pool.acquire = MagicMock(return_value=MagicMock(__aenter__=AsyncMock(return_value=conn),
                                                    __aexit__=AsyncMock(return_value=False)))
    monkeypatch.setattr(module, "init_pool", AsyncMock(return_value=pool))
    await module.init({})
    return await module.storage()


def flat(sql):
    return re.sub(r"\s+", " ", sql).strip()


def executed(conn):
    return [(flat(call.args[0]), list(call.args[1:])) for call in conn.execute.await_args_list]


async def test_the_schema_has_organizations_roles_and_offers(store, conn):
    await store.ensure_schema()

    statements = [sql for sql, _ in executed(conn)]
    assert any("api.organizations" in sql and "handle TEXT NOT NULL UNIQUE" in sql for sql in statements)
    assert any("PRIMARY KEY (organization, username, role)" in sql for sql in statements)
    assert any("api.organization_offers" in sql and "initiator TEXT NOT NULL" in sql for sql in statements)


@pytest.mark.parametrize("owner, columns", [({"user": "alice"}, ["alice", None]),
                                            ({"organization": "o1"}, [None, "o1"])])
async def test_a_founding_splits_the_owner(store, conn, owner, columns):
    await store.founded("o2", "press.amce_", owner, {"name": "Press"})

    [(sql, arguments)] = executed(conn)
    assert "ON CONFLICT (id) DO NOTHING" in sql
    assert arguments == ["o2", "press.amce_", *columns, {"name": "Press"}]


async def test_an_edit_merges_into_the_profile(store, conn):
    await store.edited("o1", {"slogan": None})

    [(sql, arguments)] = executed(conn)
    assert "profile = profile || $2::jsonb" in sql
    assert arguments == ["o1", {"slogan": None}]


async def test_a_new_offer_replaces_the_pending_one(store, conn):
    await store.offered("o1", "f2", "bob", "mia")

    [(sql, arguments)] = executed(conn)
    assert "ON CONFLICT (organization) DO UPDATE" in sql
    assert "initiator = EXCLUDED.initiator" in sql
    assert arguments == ["o1", "f2", "bob", "mia"]


async def test_only_the_matching_offer_is_closed(store, conn):
    await store.closed("o1", "f1")

    [(sql, arguments)] = executed(conn)
    assert "organization = $1 AND offer = $2" in sql
    assert arguments == ["o1", "f1"]


async def test_an_accepted_offer_hands_over_and_closes(store, conn):
    await store.accepted("o1", "f1")

    [(handover, arguments), (closing, _)] = executed(conn)
    assert "owner_user = t.recipient, owner_organization = NULL" in handover
    assert "t.offer = $2" in handover
    assert arguments == ["o1", "f1"]
    assert closing.startswith("DELETE FROM api.organization_offers")


async def test_the_configured_admin_owns_the_organization(store, conn):
    await store.configured("m1", "root")

    [(sql, arguments)] = executed(conn)
    assert "owner_user = $2, owner_organization = NULL" in sql
    assert arguments == ["m1", "root"]


async def test_an_organization_is_found_by_its_handle(store, conn):
    conn.fetchrow.return_value = {"id": "m1", "handle": "mod_"}

    assert await store.by_handle("mod_") == {"id": "m1", "handle": "mod_"}
    assert "WHERE handle = $1" in flat(conn.fetchrow.await_args.args[0])
    assert conn.fetchrow.await_args.args[1:] == ("mod_",)


async def test_a_deletion_leaves_nothing_behind(store, conn):
    await store.deleted("o1")

    assert [(sql.split(" WHERE")[0], arguments) for sql, arguments in executed(conn)] == [
        ("DELETE FROM api.organization_offers", ["o1"]),
        ("DELETE FROM api.organization_roles", ["o1"]),
        ("DELETE FROM api.organizations", ["o1"])]


async def test_the_roles_held_are_a_set(store, conn):
    conn.fetch.return_value = [{"role": "manager"}, {"role": "member"}]

    assert await store.roles_in("bob", "o1") == {"manager", "member"}
    assert conn.fetch.await_args.args[1:] == ("o1", "bob")


async def test_the_subtree_is_listed_deepest_first(store, conn):
    conn.fetch.return_value = [{"id": "o3"}, {"id": "o2"}, {"id": "o1"}]

    assert await store.subtree("o1") == ["o3", "o2", "o1"]
    assert "ORDER BY depth DESC" in flat(conn.fetch.await_args.args[0])


async def test_mine_covers_ownership_and_roles(store, conn):
    await store.mine("alice")

    sql = flat(conn.fetch.await_args.args[0])
    assert "o.owner_user = $1 OR r.username IS NOT NULL" in sql
    assert conn.fetch.await_args.args[1:] == ("alice",)


async def test_an_unknown_organization_is_none(store):
    assert await store.organization("o9") is None


async def test_a_scaling_reaches_only_the_image_still_shown(store, conn):
    await store.scaled("o1", "m1", {"large"})

    [(sql, arguments)] = executed(conn)
    assert "$2 IN (profile->'avatar'->>'media_id', profile->'header'->>'media_id')" in sql
    assert arguments == ["o1", "m1", {"large"}]

