# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest

from profed.components.api.c2s.profed.organizations.rights import authority, disposal, moderation, ownership

from _fakes import FakeOrganizations, organization_row


def tree(*roles):
    return FakeOrganizations([organization_row(),
                              organization_row("o2", "press.amce_", None, "o1"),
                              organization_row("o3", "de.press.amce_", None, "o2")],
                             roles)


async def at(store, organization_id):
    return await store.organization(organization_id)


@pytest.mark.parametrize("username, organization_id, expected", [("alice", "o1", True),
                                                                 ("alice", "o2", True),
                                                                 ("alice", "o3", False),
                                                                 ("bob", "o1", False)])
async def test_the_owner_and_the_owners_people_own(username, organization_id, expected):
    store = tree()

    assert await ownership(store, username, await at(store, organization_id)) is expected


async def test_a_manager_of_the_parent_owns_the_suborganization():
    store = tree(("o1", "bob", "manager"))

    assert await ownership(store, "bob", await at(store, "o2"))


async def test_a_member_of_the_parent_does_not():
    store = tree(("o1", "bob", "member"))

    assert not await ownership(store, "bob", await at(store, "o2"))


async def test_ownership_does_not_jump_levels():
    store = tree(("o1", "bob", "manager"))

    assert not await ownership(store, "bob", await at(store, "o3"))


async def test_a_manager_does_not_own_the_organization_he_manages():
    store = tree(("o1", "bob", "manager"))

    assert not await ownership(store, "bob", await at(store, "o1"))


async def test_a_manager_has_authority():
    store = tree(("o3", "bob", "manager"))

    assert await authority(store, "bob", await at(store, "o3"))


async def test_an_owner_has_authority():
    store = tree()

    assert await authority(store, "alice", await at(store, "o1"))


async def test_a_member_has_none():
    store = tree(("o3", "bob", "member"))

    assert not await authority(store, "bob", await at(store, "o3"))


def moderated(*roles):
    return FakeOrganizations([organization_row(), organization_row("m1", "mod_", "root")], roles)


@pytest.mark.parametrize("username, roles, expected", [("root", [], True),
                                                       ("mia", [("m1", "mia", "member")], True),
                                                       ("max", [("m1", "max", "manager")], False),
                                                       ("bob", [("o1", "bob", "member")], False)])
async def test_the_owner_and_the_members_of_the_moderators_moderate(username, roles, expected):
    assert await moderation(moderated(*roles), username) is expected


async def test_without_moderators_nobody_moderates():
    assert not await moderation(tree(), "alice")


@pytest.mark.parametrize("username, roles, expected", [("alice", [], True),
                                                       ("mia", [("m1", "mia", "member")], True),
                                                       ("bob", [("o1", "bob", "manager")], False)])
async def test_owners_and_moderators_dispose_of_an_organization(username, roles, expected):
    store = moderated(*roles)

    assert await disposal(store, username, await at(store, "o1")) is expected

