# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from unittest.mock import AsyncMock

import pytest

from profed.components.api.c2s.shared.organizations import storage
from profed.components.api.c2s.shared.organizations.acting import acting, identities, membership

from _fakes import FakeOrganizations, organization_row


@pytest.fixture
def organizations(monkeypatch):
    held = FakeOrganizations([organization_row(),
                              organization_row("o2", "press.amce_", None, "o1"),
                              organization_row("o3", "beta_", "carol"),
                              organization_row("o4", "zeta_", "carol")],
                             [("o2", "bob", "member"),
                              ("o3", "bob", "manager"),
                              ("o4", "bob", "manager"),
                              ("o4", "bob", "member")])
    monkeypatch.setattr(storage, "storage", AsyncMock(return_value=held))
    return held


@pytest.mark.parametrize("person, organization, permitted", [("alice", "o1", True),
                                                             ("bob", "o2", True),
                                                             ("bob", "o3", False),
                                                             ("alice", "o2", False),
                                                             ("dave", "o1", False)])
async def test_the_owner_and_the_members_act_for_an_organization(organizations, person, organization, permitted):
    row = await organizations.organization(organization)

    assert await membership(organizations, person, row) is permitted
    assert (await acting(person, organization) == row) is permitted


async def test_nobody_acts_for_an_unknown_organization(organizations):
    assert await acting("alice", "o9") is None


async def test_the_identities_of_a_person_are_where_it_may_act(organizations):
    assert [row["handle"] for row in await identities("bob")] == ["press.amce_", "zeta_"]


async def test_an_owner_has_the_organization_as_identity(organizations):
    assert [row["id"] for row in await identities("alice")] == ["o1"]

