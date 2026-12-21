# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest

from profed.federation.attribution import carries_attribution, narrowed, reads_attribution


def organization():
    return "https://profed.example/actors/amce_"


def person():
    return "https://profed.example/actors/alice"


def note(attributed):
    return {"id": f"{organization()}/notes/1", "type": "Note", "attributedTo": attributed, "content": "<p>Hi</p>"}


def create(attributed):
    return {"id": f"{organization()}#create/1", "type": "Create", "actor": organization(), "object": note(attributed)}


@pytest.mark.parametrize("software", ["profed", "ProFed"])
def test_profed_reads_who_posted(software):
    assert reads_attribution(software)


@pytest.mark.parametrize("software", ["mastodon", "akkoma", "misskey", "iceshrimp.net", "friendica", "", None])
def test_every_other_server_does_not(software):
    assert not reads_attribution(software)


def test_profed_gets_the_whole_list():
    assert narrowed(create([organization(), person()]), "profed") == create([organization(), person()])


@pytest.mark.parametrize("software", ["mastodon", None])
def test_any_other_server_gets_the_organization_alone(software):
    assert narrowed(create([organization(), person()]), software) == create(organization())


def test_a_note_on_its_own_is_narrowed_as_well():
    assert narrowed(note([organization(), person()]), "mastodon") == note(organization())


def test_a_single_author_stays_as_it_is():
    assert narrowed(create(person()), "mastodon") == create(person())


def test_an_activity_with_an_address_as_object_is_left_alone():
    announce = {"id": f"{organization()}#announce/1", "type": "Announce", "actor": organization(), "object": person()}

    assert narrowed(announce, "mastodon") == announce


def test_an_empty_list_is_left_alone():
    assert narrowed(note([]), "mastodon") == note([])


def test_the_document_handed_in_is_not_changed():
    original = create([organization(), person()])

    narrowed(original, "mastodon")

    assert original == create([organization(), person()])


@pytest.mark.parametrize("document", [create([organization(), person()]), note([organization(), person()])])
def test_a_list_of_authors_is_worth_narrowing(document):
    assert carries_attribution(document)


@pytest.mark.parametrize("document", [create(organization()),
                                      note(person()),
                                      note([]),
                                      {"type": "Announce", "object": person()},
                                      {"type": "Delete", "object": {"id": person(), "type": "Tombstone"}}])
def test_anything_else_is_sent_as_it_is(document):
    assert not carries_attribution(document)

