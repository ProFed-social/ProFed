# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest

from profed.models.activity_pub.audience import about_its_actor, audience_of, recipients_of, visibility_of
from profed.models.activity_pub.vocabulary import public_collection


ALICE = "https://example.com/actors/alice"

BOB = "https://r.example/users/bob"


def created(**addressing):
    return {"id": f"{ALICE}#create/1",
            "type": "Create",
            "actor": ALICE,
            "object": {"id": f"{ALICE}/notes/1", **addressing}}


def test_the_public_collection_makes_it_public():
    assert visibility_of(created(to=[public_collection()], cc=[f"{ALICE}/followers"])) == "public"


def test_the_public_collection_in_cc_still_makes_it_public():
    assert visibility_of(created(to=[f"{ALICE}/followers"], cc=[public_collection()])) == "public"


def test_the_authors_followers_alone_make_it_followers_only():
    assert visibility_of(created(to=[f"{ALICE}/followers"], cc=[])) == "followers"


def test_named_actors_alone_make_it_direct():
    assert visibility_of(created(to=[BOB], cc=[])) == "direct"


def test_another_actors_followers_do_not_make_it_followers_only():
    assert visibility_of(created(to=[f"{BOB}/followers"], cc=[])) == "direct"


def test_the_addressing_of_the_activity_counts_too():
    assert visibility_of({"type": "Create",
                          "actor": ALICE,
                          "to": [public_collection()],
                          "object": {"id": "x"}}) == "public"


def test_an_activity_without_an_inner_object_is_read_as_well():
    assert visibility_of({"type": "Follow", "actor": ALICE, "to": [BOB], "object": BOB}) == "direct"


def test_without_an_actor_the_first_author_of_a_list_owns_the_followers():
    note = {"attributedTo": [ALICE, "https://example.com/actors/carol"], "to": [f"{ALICE}/followers"]}

    assert visibility_of({"type": "Create", "object": note}) == "followers"


def test_a_bare_note_names_its_author_itself():
    assert visibility_of({"id": f"{ALICE}/notes/1",
                          "type": "Note",
                          "attributedTo": [{"type": "Organization", "id": ALICE}],
                          "to": [f"{ALICE}/followers"]}) == "followers"


def test_the_recipients_are_the_named_actors():
    assert recipients_of(created(to=[BOB], cc=[f"{ALICE}/followers", public_collection()])) == [BOB]


def test_the_recipients_are_sorted_and_free_of_duplicates():
    assert recipients_of({"type": "Create",
                          "actor": ALICE,
                          "to": [BOB],
                          "object": {"id": "x", "to": [BOB], "cc": ["https://a.test/z"]}}) == \
           ["https://a.test/z", BOB]


def test_a_post_to_nobody_has_no_recipients():
    assert recipients_of(created(to=[public_collection()], cc=[f"{ALICE}/followers"])) == []


def actor() -> str:
    return "https://a.test/users/17"


@pytest.mark.parametrize("subject", [actor(), {"id": actor(), "type": "Person"}])
def test_an_activity_can_be_about_its_own_actor(subject):
    assert about_its_actor({"actor": actor(), "object": subject})
    assert about_its_actor({"actor": {"id": actor()}, "object": subject})


@pytest.mark.parametrize("activity", [{"actor": actor(), "object": {"id": "https://a.test/notes/1"}},
                                      {"actor": actor(), "object": "https://a.test/users/18"},
                                      {"actor": actor()},
                                      {"object": {"type": "Note"}},
                                      {}])
def test_other_activities_are_not_about_their_actor(activity):
    assert not about_its_actor(activity)


@pytest.mark.parametrize("to", ["https://www.w3.org/ns/activitystreams#Public",
                                ["https://www.w3.org/ns/activitystreams#Public", None, 17, "", []]])
def test_the_audience_may_be_a_single_address_and_holds_only_addresses(to):
    assert audience_of({"to": to}) == {"https://www.w3.org/ns/activitystreams#Public"}
    assert visibility_of({"actor": "https://a.example/a", "to": to}) == "public"

