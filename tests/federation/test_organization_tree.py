# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import re
from unittest.mock import AsyncMock, MagicMock

import pytest

from profed.federation.organization_tree import OrganizationTree


@pytest.fixture
def conn():
    return MagicMock(execute=AsyncMock(), fetch=AsyncMock(return_value=[]), fetchrow=AsyncMock(return_value=None))


@pytest.fixture
def tree(conn):
    connected = MagicMock(__aenter__=AsyncMock(return_value=conn), __aexit__=AsyncMock(return_value=False))
    return OrganizationTree(MagicMock(acquire=MagicMock(return_value=connected)), "woods")


def flat(sql):
    return re.sub(r"\s+", " ", sql).strip()


def said(call):
    return flat(call.args[0]), list(call.args[1:])


def last(mock):
    return said(mock.await_args_list[-1])


def test_a_handle_continues_with_the_one_above_or_ends(tree):
    assert flat(tree.founded_handle()) == ("$2::text || COALESCE((SELECT '.' || above.handle "
                                           "FROM woods.organizations AS above WHERE above.id = $3::text), '_')")


def test_an_organization_is_known_by_its_id(tree):
    assert flat(tree.known("$7")) == "EXISTS (SELECT 1 FROM woods.organizations AS known WHERE known.id = $7::text)"


async def test_an_organization_has_one_offer_at_most(tree, conn):
    await tree.ensure_offers()

    sql, _ = last(conn.execute)
    assert "UNLOGGED TABLE IF NOT EXISTS woods.organization_offers (organization TEXT PRIMARY KEY" in sql


@pytest.mark.parametrize("found, circular", [({"id": "o1"}, True), (None, False)])
async def test_a_circle_is_looked_for_through_owners_and_offers(tree, conn, found, circular):
    conn.fetchrow.return_value = found

    assert await tree.is_circular("o1", "o3") is circular

    sql, arguments = last(conn.fetchrow)
    assert "SELECT $2::text AS id UNION SELECT belonging.owner FROM reached JOIN" in sql
    assert ("SELECT id, owner_organization AS owner FROM woods.organizations WHERE owner_organization IS NOT NULL "
            "UNION ALL SELECT organization, recipient_organization FROM woods.organization_offers "
            "WHERE recipient_organization IS NOT NULL") in sql
    assert sql.endswith("SELECT id FROM reached WHERE id = $1")
    assert arguments == ["o1", "o3"]


async def test_new_handles_reach_everything_below_from_the_top_down(tree, conn):
    conn.fetch.return_value = [{"id": "o2", "depth": 2}, {"id": "o3", "depth": 1}, {"id": "o1", "depth": 0}]

    assert [row["id"] for row in await tree.handles_derived("o1")] == ["o1", "o3", "o2"]

    sql, arguments = last(conn.fetch)
    assert "SELECT own.id, own.segment || COALESCE('.' || above.handle, '_') AS handle, 0 AS depth" in sql
    assert "ON above.id = own.owner_organization WHERE own.id = $1" in sql
    assert "SELECT child.id, child.segment || '.' || below.handle, below.depth + 1" in sql
    assert "JOIN below ON child.owner_organization = below.id" in sql
    assert "SET handle = below.handle FROM below WHERE organization.id = below.id RETURNING organization.*" in sql
    assert arguments == ["o1"]


async def test_a_new_name_counts_only_where_it_was_meant_for(tree, conn):
    conn.fetchrow.return_value = {"id": "o2"}
    conn.fetch.return_value = [{"id": "o2", "depth": 0}]

    assert await tree.renamed("o2", "o1", "media") == [{"id": "o2", "depth": 0}]
    assert last(conn.fetchrow) == ("UPDATE woods.organizations SET segment = $3 WHERE id = $1 AND "
                                   "owner_organization IS NOT DISTINCT FROM $2 RETURNING id",
                                   ["o2", "o1", "media"])


async def test_a_new_name_for_another_place_changes_nothing(tree, conn):
    assert await tree.renamed("o2", "o1", "media") == []
    conn.fetch.assert_not_awaited()


@pytest.mark.parametrize("recipient, columns", [({"user": "bob"}, [None, "bob"]),
                                                ({"organization": "o5"}, ["o5", None])])
async def test_an_offer_replaces_the_one_before(tree, conn, recipient, columns):
    await tree.offered("o1", "f1", recipient, "mia")

    sql, [organization, target, offer, user, initiator] = last(conn.execute)
    assert "ON CONFLICT (organization) DO UPDATE SET offer = EXCLUDED.offer, " in sql
    assert "recipient_user = EXCLUDED.recipient_user, recipient_organization = EXCLUDED.recipient_organization" in sql
    assert "initiator = EXCLUDED.initiator" in sql
    assert ([target, user], organization, offer, initiator) == (columns, "o1", "f1", "mia")


async def test_an_offer_counts_only_between_known_organizations_without_a_circle(tree, conn):
    await tree.offered("o1", "f1", {"organization": "o5"}, "mia")

    sql, _ = last(conn.execute)
    assert (f"WHERE {flat(tree.known('$1'))} AND ($2::text IS NULL OR {flat(tree.known('$2'))}) AND "
            "$1::text NOT IN (SELECT id FROM reached WHERE id IS NOT NULL)") in sql


async def test_only_the_matching_offer_is_closed(tree, conn):
    await tree.closed("o1", "f1")

    assert last(conn.execute) == ("DELETE FROM woods.organization_offers WHERE organization = $1 AND offer = $2",
                                  ["o1", "f1"])


async def test_an_accepted_offer_moves_the_organization_and_is_closed(tree, conn):
    conn.fetchrow.return_value = {"former": "o1"}
    conn.fetch.return_value = [{"id": "o2", "depth": 0}]

    assert await tree.accepted("o2", "f1", "media") == {"former": "o1", "organizations": [{"id": "o2", "depth": 0}]}

    sql, arguments = last(conn.fetchrow)
    assert ("SET owner_user = accepted.recipient_user, owner_organization = accepted.recipient_organization, "
            "segment = COALESCE($3::text, organization.segment)") in sql
    assert ("previous.id = organization.id AND accepted.organization = organization.id AND accepted.offer = $2 AND "
            "($3::text IS NOT NULL OR organization.owner_organization IS NULL)") in sql
    assert sql.endswith("RETURNING previous.owner_organization AS former")
    assert arguments == ["o2", "f1", "media"]
    assert last(conn.execute)[1] == ["o2", "f1"]


async def test_an_offer_gone_meanwhile_moves_nothing(tree, conn):
    assert await tree.accepted("o2", "f1", "media") is None
    conn.fetch.assert_not_awaited()


async def test_the_configured_admin_owns_the_organization(tree, conn):
    await tree.configured("m1", "root")

    assert last(conn.execute) == ("UPDATE woods.organizations SET owner_user = $2, owner_organization = NULL "
                                  "WHERE id = $1",
                                  ["m1", "root"])


async def test_a_deletion_takes_everything_below_and_the_offers_along(tree, conn):
    conn.fetch.return_value = [{"id": "o1", "depth": 0}, {"id": "o3", "depth": 2}, {"id": "o2", "depth": 1}]

    assert [row["id"] for row in await tree.deleted("o1")] == ["o3", "o2", "o1"]

    sql, arguments = last(conn.fetch)
    assert "JOIN below ON child.owner_organization = below.id) DELETE FROM woods.organizations AS organization" in sql
    assert "USING below WHERE organization.id = below.id" in sql
    assert arguments == ["o1"]
    assert last(conn.execute) == ("DELETE FROM woods.organization_offers WHERE organization = ANY($1::text[]) OR "
                                  "recipient_organization = ANY($1::text[])",
                                  [["o3", "o2", "o1"]])

