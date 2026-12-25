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


def asked(call):
    return flat(call.await_args.args[0]), list(call.await_args.args[1:])


async def test_the_schema_has_organizations_roles_and_offers(store, conn):
    await store.ensure_schema()

    statements = [sql for sql, _ in executed(conn)]
    assert any("EXISTS api.organizations (" in sql and "segment TEXT NOT NULL" in sql for sql in statements)
    assert any("INDEX" in sql and "api.organizations (handle)" in sql for sql in statements)
    assert not any("UNIQUE" in sql for sql in statements)
    assert any("PRIMARY KEY (organization, username, role)" in sql for sql in statements)
    assert any("api.organization_offers" in sql for sql in statements)


@pytest.mark.parametrize("owner, columns", [({"user": "alice"}, ["alice", None]),
                                            ({"organization": "o1"}, [None, "o1"])])
async def test_a_founding_splits_the_owner(store, conn, owner, columns):
    await store.founded("o2", "press", owner, {"name": "Press"})

    sql, arguments = asked(conn.fetchrow)
    assert "ON CONFLICT (id) DO NOTHING RETURNING id" in sql
    assert arguments == ["o2", "press", *reversed(columns), {"name": "Press"}]


async def test_a_founding_takes_the_handle_of_the_parent_and_needs_it(store, conn):
    await store.founded("o2", "press", {"organization": "o1"}, {})

    sql, _ = asked(conn.fetchrow)
    assert ("$2::text || COALESCE((SELECT '.' || above.handle FROM api.organizations AS above "
            "WHERE above.id = $3::text), '_')") in sql
    assert "WHERE $3::text IS NULL OR EXISTS (SELECT 1 FROM api.organizations AS known" in sql


@pytest.mark.parametrize("row, founded", [({"id": "o2"}, True), (None, False)])
async def test_a_founding_says_whether_it_counts(store, conn, row, founded):
    conn.fetchrow.return_value = row

    assert await store.founded("o2", "press", {"organization": "o1"}, {}) is founded


async def test_an_edit_merges_into_the_profile(store, conn):
    await store.edited("o1", {"slogan": None})

    [(sql, arguments)] = executed(conn)
    assert "profile = profile || $2::jsonb" in sql
    assert arguments == ["o1", {"slogan": None}]


async def test_an_organization_is_found_by_its_handle(store, conn):
    conn.fetchrow.return_value = {"id": "m1", "handle": "mod_"}

    assert await store.by_handle("mod_") == {"id": "m1", "handle": "mod_"}
    assert "WHERE handle = $1" in flat(conn.fetchrow.await_args.args[0])
    assert conn.fetchrow.await_args.args[1:] == ("mod_",)


async def test_a_deletion_leaves_nothing_behind(store, conn):
    conn.fetch.return_value = [{"id": "o1", "depth": 0}, {"id": "o2", "depth": 1}]

    assert [row["id"] for row in await store.deleted("o1")] == ["o2", "o1"]

    [_, roles] = executed(conn)
    assert roles == ("DELETE FROM api.organization_roles WHERE organization = ANY($1::text[])", [["o2", "o1"]])


async def test_an_offer_names_the_handle_of_the_organization_it_goes_to(store, conn):
    conn.fetchrow.return_value = {"offer": "f1", "recipient_handle": "beta_"}

    assert await store.offer("o1") == {"offer": "f1", "recipient_handle": "beta_"}

    sql, arguments = asked(conn.fetchrow)
    assert "LEFT JOIN api.organizations AS recipient ON recipient.id = t.recipient_organization" in sql
    assert arguments == ["o1"]


async def test_offers_reach_the_person_and_who_manages_the_organization_or_the_one_above(store, conn):
    await store.offers_for("alice")

    sql, arguments = asked(conn.fetch)
    assert "WHERE t.recipient_user = $1 OR EXISTS" in sql
    assert "r.username = $1 AND r.role = 'manager'" in sql
    assert "answering.id IN (recipient.id, recipient.owner_organization)" in sql
    assert "(answering.owner_user = $1 OR r.username IS NOT NULL)" in sql
    assert arguments == ["alice"]


async def test_the_roles_held_are_a_set(store, conn):
    conn.fetch.return_value = [{"role": "manager"}, {"role": "member"}]

    assert await store.roles_in("bob", "o1") == {"manager", "member"}
    assert conn.fetch.await_args.args[1:] == ("o1", "bob")


async def test_mine_covers_ownership_and_roles(store, conn):
    await store.mine("alice")

    sql = flat(conn.fetch.await_args.args[0])
    assert "o.owner_user = $1 OR r.username IS NOT NULL" in sql
    assert conn.fetch.await_args.args[1:] == ("alice",)


async def test_children_come_with_the_roles_of_the_person(store, conn):
    await store.children_for("o1", "alice")

    sql = flat(conn.fetch.await_args.args[0])
    assert "WHERE o.owner_organization = $2 GROUP BY" in sql
    assert "r.username = $1" in sql
    assert conn.fetch.await_args.args[1:] == ("alice", "o1")


async def test_an_unknown_organization_is_none(store):
    assert await store.organization("o9") is None


async def test_a_scaling_reaches_only_the_image_still_shown(store, conn):
    await store.scaled("o1", "m1", {"large"})

    [(sql, arguments)] = executed(conn)
    assert "$2 IN (profile->'avatar'->>'media_id', profile->'header'->>'media_id')" in sql
    assert arguments == ["o1", "m1", {"large"}]

