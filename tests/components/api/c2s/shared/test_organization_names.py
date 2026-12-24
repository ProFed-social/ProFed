# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import re
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock

import pytest

from profed.components.api.c2s.shared.organizations import names


@pytest.fixture
def conn():
    return MagicMock(execute=AsyncMock(), fetchrow=AsyncMock(return_value=None))


@pytest.fixture
async def store(conn, monkeypatch):
    pool = MagicMock()
    pool.acquire = MagicMock(return_value=MagicMock(__aenter__=AsyncMock(return_value=conn),
                                                    __aexit__=AsyncMock(return_value=False)))
    monkeypatch.setattr(names, "init_pool", AsyncMock(return_value=pool))
    init, storage = names.held()
    await init({})
    return await storage()


def said(call):
    return re.sub(r"\s+", " ", call.args[0]).strip(), list(call.args[1:])


def executed(conn):
    return [said(call) for call in conn.execute.await_args_list]


def at():
    return datetime(2026, 12, 23, tzinfo=timezone.utc)


async def test_a_name_belongs_to_its_place_and_can_be_found_by_its_holder(store, conn):
    await store.ensure_schema()

    [(table, _), (index, _)] = executed(conn)
    assert "UNLOGGED TABLE IF NOT EXISTS api.organization_names" in table and "PRIMARY KEY (parent, segment)" in table
    assert "INDEX IF NOT EXISTS" in index and "api.organization_names (organization)" in index


@pytest.mark.parametrize("parent, stored", [(None, ""), ("o1", "o1")])
async def test_a_claim_counts_and_ends_the_lock(store, conn, parent, stored):
    await store.claimed("o2", parent, "press")

    [(sql, arguments)] = executed(conn)
    assert "VALUES ($1, $2, $3, 1) ON CONFLICT (parent, segment) DO UPDATE" in sql
    assert "claims = organization_names.claims + 1, released_at = NULL" in sql
    assert arguments == [stored, "press", "o2"]


async def test_a_release_keeps_the_time_of_earlier_ones(store, conn):
    await store.released(["o2", "o1"], at())

    assert executed(conn) == [("UPDATE api.organization_names SET released_at = $2 "
                               "WHERE organization = ANY($1::text[]) AND released_at IS NULL",
                               [["o2", "o1"], at()])]


async def test_an_exchange_releases_first_and_claims_the_new_place(store, conn):
    await store.exchanged("o2", "o5", "acme", at())

    [(release, released), (claim, claimed)] = executed(conn)
    assert (release.startswith("UPDATE"), released) == (True, [["o2"], at()])
    assert (claim.startswith("INSERT"), claimed) == (True, ["o5", "acme", "o2"])


@pytest.mark.parametrize("parent, stored", [(None, ""), ("o5", "o5")])
async def test_a_wasted_claim_counts_without_holder_and_lock(store, conn, parent, stored):
    await store.wasted(parent, "acme")

    [(sql, arguments)] = executed(conn)
    assert "(parent, segment, organization, claims, released_at) VALUES ($1, $2, NULL, 1, to_timestamp(0))" in sql
    assert sql.endswith("ON CONFLICT (parent, segment) DO UPDATE SET claims = organization_names.claims + 1")
    assert arguments == [stored, "acme"]


@pytest.mark.parametrize("parent, stored", [(None, ""), ("o1", "o1")])
async def test_a_name_tells_its_claims_and_its_release(store, conn, parent, stored):
    conn.fetchrow.return_value = {"claims": 2, "released_at": at()}

    assert await store.claim(parent, "press") == {"claims": 2, "released_at": at()}
    assert said(conn.fetchrow.await_args)[1] == [stored, "press"]


async def test_the_holder_is_found_from_the_root_down(store, conn):
    conn.fetchrow.return_value = {"organization": "o2"}

    assert await store.holder("press.amce_") == "o2"

    sql, arguments = said(conn.fetchrow.await_args)
    assert "name.parent = path.organization AND name.segment = ($1::text[])[path.depth + 1]" in sql
    assert "WHERE depth = cardinality($1::text[])" in sql
    assert arguments == [["amce", "press"]]


async def test_a_name_never_used_has_no_holder(store):
    assert await store.holder("nobody_") is None


async def test_an_uninitialised_storage_says_so():
    init, storage = names.held()

    with pytest.raises(RuntimeError, match="organization names"):
        await storage()

