# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest

from profed.models.activity_pub.moving import also_known_as, moved_to, moving


def old():
    return "https://old.example/users/acme"


def new():
    return "https://new.example/users/acme"


@pytest.mark.parametrize("stated, target", [(new(), new()),
                                            ({"id": new(), "type": "Person"}, new()),
                                            (None, None),
                                            ("", None),
                                            ("http://new.example/users/acme", None),
                                            ("acct:acme@new.example", None),
                                            ([new()], None),
                                            (17, None)])
def test_an_actor_may_name_its_new_address(stated, target):
    assert moved_to({"movedTo": stated}) == target


def test_an_actor_without_a_new_address_has_none():
    assert (moved_to({}), also_known_as({})) == (None, [])


@pytest.mark.parametrize("stated, known", [([old(), new()], [old(), new()]),
                                           (old(), [old()]),
                                           ([{"id": old()}, 17, None, "@acme@old.example"], [old()]),
                                           (None, [])])
def test_former_addresses_come_as_a_list_or_alone(stated, known):
    assert also_known_as({"alsoKnownAs": stated}) == known


def test_only_so_many_former_addresses_are_read():
    assert len(also_known_as({"alsoKnownAs": [f"https://a.example/{n}" for n in range(300)]})) == 256


def move(**changes):
    return {"type": "Move", "actor": old(), "object": old(), "target": new(), **changes}


@pytest.mark.parametrize("activity", [move(), move(object={"id": old()}), move(target={"id": new()})])
def test_a_move_leads_from_the_actor_to_the_target(activity):
    assert moving(activity) == (old(), new())


@pytest.mark.parametrize("activity", [move(type="Update"),
                                      move(object="https://old.example/users/other"),
                                      move(actor=new()),
                                      move(target=old()),
                                      move(target=None),
                                      move(target="acme"),
                                      {"type": "Move", "object": old(), "target": new()}])
def test_everything_else_is_no_move(activity):
    assert moving(activity) is None

