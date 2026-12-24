# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest

from profed.models.activity_pub.attribution import attributed_ids, credited, origin


def organization():
    return "https://pro.example/actors/amce_"


def member():
    return "https://pro.example/actors/alice"


@pytest.mark.parametrize("value,ids", [(organization(), [organization()]),
                                       ([organization(), member()], [organization(), member()]),
                                       ([{"type": "Organization", "id": organization()},
                                         {"type": "Person", "id": member()}], [organization(), member()]),
                                       ({"type": "Person", "id": member()}, [member()]),
                                       ([organization(), {"type": "Person"}, 7, None, member()],
                                        [organization(), member()]),
                                       (None, []),
                                       ([], [])])
def test_authors_are_read_as_addresses_or_objects_with_an_id(value, ids):
    assert attributed_ids(value) == ids


def test_the_members_after_the_organization_are_credited():
    assert credited(organization(), [organization(), member()]) == [member()]


def test_members_given_as_objects_are_credited_too():
    assert credited(organization(), [{"id": organization()}, {"type": "Person", "id": member()}]) == [member()]


def test_a_single_author_credits_no_one():
    assert credited(organization(), organization()) == []


def test_a_list_that_does_not_start_with_the_actor_credits_no_one():
    assert credited(organization(), [member(), organization(), "https://pro.example/actors/bob"]) == []


@pytest.mark.parametrize("member", ["https://other.example/actors/alice",
                                    "http://pro.example/actors/alice",
                                    "https://pro.example:8443/actors/alice"])
def test_a_member_on_another_server_is_not_credited(member):
    assert credited(organization(), [organization(), member]) == []


def test_the_server_name_is_compared_without_case():
    assert credited(organization(), [organization(), "https://PRO.example/actors/alice"]) == [
        "https://PRO.example/actors/alice"]


def test_the_actor_and_repeated_members_are_credited_once_at_most():
    assert credited(organization(), [organization(), member(), organization(), member()]) == [member()]


def test_without_an_actor_no_one_is_credited():
    assert credited("", ["", member()]) == []


def test_an_address_that_cannot_be_taken_apart_has_an_origin_of_its_own():
    assert origin("http://[::1") == ("", "http://[::1")
    assert origin("http://[::1") != origin("http://[::2")

