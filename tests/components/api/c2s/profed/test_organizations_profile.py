# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest
from starlette.datastructures import FormData

from profed.components.api.c2s.profed.organizations.profile import changed, shown, submitted


def form(*pairs, **values):
    return FormData([*pairs, *values.items()])


def test_nothing_submitted_changes_nothing():
    assert submitted(form()) == {}


def test_texts_are_trimmed_and_empty_ones_cleared():
    assert submitted(form(display_name=" AMCE ", slogan="", industry=" C ")) == {"name": "AMCE",
                                                                                 "slogan": None,
                                                                                 "industry": "C"}


def test_the_note_becomes_html():
    assert submitted(form(note="We **make** things")) == {"summary": "<p>We <strong>make</strong> things</p>"}


def test_an_empty_note_clears_the_summary():
    assert submitted(form(note="  ")) == {"summary": None}


def test_a_year_is_a_number_or_nothing():
    assert (submitted(form(founded="1998")), submitted(form(founded=""))) == ({"founded": 1998}, {"founded": None})


def test_specialities_come_one_per_line():
    assert submitted(form(specialities="Welding\r\n\r\n Statics \n")) == {"specialities": ["Welding", "Statics"]}


def test_languages_are_separated_by_commas():
    assert submitted(form(languages="en, de,,")) == {"languages": ["en", "de"]}


def test_fields_keep_their_order_and_need_both_parts():
    assert submitted(form(("fields_attributes[1][name]", "Phone"),
                          ("fields_attributes[1][value]", "+41 44 000 00 00"),
                          ("fields_attributes[0][name]", "Website"),
                          ("fields_attributes[0][value]", "https://amce.example"),
                          ("fields_attributes[2][name]", ""),
                          ("fields_attributes[2][value]", ""))) == {
        "fields": [{"name": "Website", "value": "https://amce.example"},
                   {"name": "Phone", "value": "+41 44 000 00 00"}]}


def test_an_emptied_field_list_is_submitted_as_empty():
    assert submitted(form(("fields_attributes[0][name]", ""))) == {"fields": []}


def test_locations_are_collected_and_marked():
    assert submitted(form(("locations[0][locality]", "Zürich"),
                          ("locations[0][country]", "CH"),
                          ("locations[0][headquarters]", "on"),
                          ("locations[1][locality]", ""),
                          ("locations[1][headquarters]", "on"))) == {
        "locations": [{"name": None,
                       "street": None,
                       "postal_code": None,
                       "locality": "Zürich",
                       "region": None,
                       "country": "CH",
                       "headquarters": True}]}


@pytest.mark.parametrize("value,credit", [("true", True), ("on", True), ("false", False), ("", False)])
def test_crediting_members_is_a_switch(value, credit):
    assert submitted(form(credit_members=value)) == {"credit_members": credit}


def test_a_profile_credits_its_members_unless_told_otherwise():
    assert (shown({})["credit_members"], shown({"credit_members": False})["credit_members"]) == (True, False)


def test_switching_off_crediting_members_is_a_change():
    assert (changed({}, {"credit_members": False}), changed({}, {"credit_members": True})) == (
        {"credit_members": False}, {})


def test_only_what_differs_from_the_profile_is_changed():
    assert changed({"name": "AMCE", "languages": ["en"]},
                   {"name": "AMCE", "languages": ["en", "de"], "industry": None}) == {"languages": ["en", "de"]}


def test_the_shown_profile_is_complete_and_carries_the_note():
    profile = shown({"name": "AMCE", "summary": "<p>We <em>make</em> things</p>"})

    assert (profile["name"], profile["note"], profile["specialities"], profile["kind"]) == ("AMCE",
                                                                                            "We *make* things",
                                                                                            [],
                                                                                            None)


@pytest.mark.parametrize("summary", [None, ""])
def test_a_profile_without_summary_has_an_empty_note(summary):
    assert shown({"summary": summary})["note"] == ""


def pictured(variants: list[str]) -> dict:
    return shown({"avatar": {"media_id": "m1", "variants": variants},
                  "header": {"media_id": "m2", "variants": variants}})


def test_the_shown_profile_carries_the_addresses_of_its_images(fake_media_storage):
    originals, scaled = pictured([]), pictured(["large", "small", "wide"])

    assert (originals["avatar"], originals["header"]) == ("https://fake.example.com/m1", "https://fake.example.com/m2")
    assert (scaled["avatar"], scaled["header"]) == ("https://fake.example.com/m1_large",
                                                    "https://fake.example.com/m2_wide")


def test_a_profile_without_images_shows_none():
    assert (shown({})["avatar"], shown({"header": None})["header"]) == (None, None)


def test_a_form_cannot_name_a_stored_image():
    assert submitted(form(avatar="m1", header="m2")) == {}

