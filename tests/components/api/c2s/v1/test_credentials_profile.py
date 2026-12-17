# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import json

import pytest
from fastapi import HTTPException
from starlette.datastructures import FormData

from profed.components.api.c2s.v1.accounts.credentials import profile
from profed.models import Resume
from profed.models.mastodon import Account


def recorded_resume() -> dict:
    return {"experience": [{"name": "Engineer", "organization": "Example AG", "description": "Built *things*"}],
            "education": [],
            "skills": [{"name": "Python"}],
            "projects": [],
            "references": []}


def account() -> Account:
    return Account(id="1",
                   username="alice",
                   acct="alice@example.com",
                   display_name="Alice Example",
                   note="<p>Senior <strong>Engineer</strong></p>",
                   url="https://example.com/@alice",
                   fields=[{"name": "Web", "value": "https://alice.example", "verified_at": None}],
                   resume=Resume(experience=[{"name": "Engineer",
                                              "organization": "Example AG",
                                              "description": "<p>Built <em>things</em></p>"}],
                                 skills=[{"name": "Python"}]),
                   source={"privacy": "public",
                           "sensitive": False,
                           "language": "en",
                           "note": "Senior **Engineer**",
                           "fields": [{"name": "Web", "value": "https://alice.example"}],
                           "profed_resume": recorded_resume()})


def resume_field(**sections) -> str:
    return json.dumps({"experience": [], "education": [], "skills": [], "projects": [], "references": [], **sections})


def test_only_what_the_form_carries_is_submitted():
    assert profile.submitted(FormData([("display_name", " Alice  ")]), "alice") == {"display_name": "Alice"}


def test_an_empty_display_name_falls_back_to_the_username():
    assert profile.submitted(FormData([("display_name", "")]), "alice") == {"display_name": "alice"}


def test_the_note_is_submitted_as_markdown():
    assert profile.submitted(FormData([("note", "Senior **Engineer**\n")]), "alice") == {"note": "Senior **Engineer**"}


def test_fields_come_in_index_order_without_empty_pairs():
    submitted = profile.submitted(FormData([("fields_attributes[10][name]", "Code"),
                                            ("fields_attributes[10][value]", "https://code.example"),
                                            ("fields_attributes[3][name]", "Web"),
                                            ("fields_attributes[3][value]", "https://alice.example"),
                                            ("fields_attributes[12][name]", ""),
                                            ("fields_attributes[12][value]", "")]),
                                  "alice")

    assert submitted == {"fields": [{"name": "Web", "value": "https://alice.example"},
                                    {"name": "Code", "value": "https://code.example"}]}


def test_a_field_without_value_is_dropped():
    assert profile.submitted(FormData([("fields_attributes[0][name]", "Web"),
                                       ("fields_attributes[0][value]", "")]),
                             "alice") == {"fields": []}


@pytest.mark.parametrize("value, expected", [("true", True), ("1", True), ("on", True), ("false", False), ("0", False)])
def test_the_switches_are_booleans(value, expected):
    assert profile.submitted(FormData([("locked", value), ("bot", value), ("discoverable", value)]), "alice") == {
        "locked": expected,
        "bot": expected,
        "discoverable": expected}


def test_the_resume_is_read_from_its_field():
    submitted = profile.submitted(FormData([("profed_resume", resume_field(skills=[{"name": "Python"}]))]), "alice")

    assert submitted["profed_resume"]["skills"] == [{"name": "Python"}]


def test_empty_values_in_resume_entries_do_not_count():
    submitted = profile.submitted(FormData([("profed_resume",
                                             resume_field(experience=[{"name": "Engineer",
                                                                       "url": "",
                                                                       "technologies": [],
                                                                       "end": None}]))]),
                                  "alice")

    assert submitted["profed_resume"]["experience"] == [{"name": "Engineer"}]


@pytest.mark.parametrize("value", ["not json", json.dumps({"experience": "not a list"}), json.dumps([1, 2])])
def test_a_broken_resume_is_refused(value):
    with pytest.raises(HTTPException) as refused:
        profile.submitted(FormData([("profed_resume", value)]), "alice")

    assert (refused.value.status_code, refused.value.detail) == (422, "invalid_resume")


def test_the_recorded_profile_comes_from_the_account_and_its_source():
    assert profile.recorded(account()) == {"display_name": "Alice Example",
                                           "note": "Senior **Engineer**",
                                           "fields": [{"name": "Web", "value": "https://alice.example"}],
                                           "locked": False,
                                           "bot": False,
                                           "discoverable": None,
                                           "profed_resume": recorded_resume()}


def test_nothing_is_written_when_nothing_changed():
    unchanged = profile.submitted(FormData([("display_name", "Alice Example"),
                                            ("note", "Senior **Engineer**"),
                                            ("fields_attributes[0][name]", "Web"),
                                            ("fields_attributes[0][value]", "https://alice.example"),
                                            ("locked", "false"),
                                            ("bot", "false"),
                                            ("profed_resume", json.dumps(recorded_resume()))]),
                                  "alice")

    assert profile.events(unchanged, account(), "alice") == []


def test_a_note_written_differently_but_rendering_the_same_writes_nothing():
    assert profile.events({"note": "Senior __Engineer__"}, account(), "alice") == []


def test_a_changed_note_is_written_as_html():
    events = profile.events({"note": "Lead **Engineer**"}, account(), "alice")

    assert events == [("profile_edited", {"summary": "<p>Lead <strong>Engineer</strong></p>"})]


def test_only_the_changed_parts_are_written():
    events = profile.events({"display_name": "Alice Example", "locked": True, "bot": False}, account(), "alice")

    assert events == [("profile_edited", {"locked": True})]


def test_the_username_as_display_name_clears_the_name():
    assert profile.events({"display_name": "alice"}, account(), "alice") == [("profile_edited", {"name": None})]


def test_a_changed_resume_is_written_with_html_descriptions():
    resume = {**recorded_resume(),
              "experience": [{"name": "Engineer", "organization": "Example AG", "description": "Built *more*"}]}

    events = profile.events({"profed_resume": resume}, account(), "alice")

    assert events == [("cv_changed", {"resume": {**resume,
                                                 "experience": [{"name": "Engineer",
                                                                 "organization": "Example AG",
                                                                 "description": "<p>Built <em>more</em></p>"}]}})]


def test_a_new_user_is_created_with_a_key_pair():
    [(event_type, payload)] = profile.events({"display_name": "Alice", "note": "Hi", "locked": False}, None, "alice")

    assert event_type == "created"
    assert (payload["name"], payload["summary"], payload["locked"]) == ("Alice", "<p>Hi</p>", False)
    assert payload["public_key_pem"].startswith("-----BEGIN PUBLIC KEY-----")
    assert payload["private_key_pem"].startswith("-----BEGIN PRIVATE KEY-----")


def test_a_new_user_without_a_name_has_none():
    [(_, payload)] = profile.events({"display_name": "alice"}, None, "alice")

    assert payload["name"] is None


def test_creating_a_user_twice_writes_the_same_message():
    assert profile.creation("alice") == profile.creation("alice") != profile.creation("bob")


def test_the_answer_shows_the_saved_profile():
    answered = profile.answered(account(),
                                {"display_name": "Alice", "note": "Lead **Engineer**", "discoverable": True},
                                {"privacy": "private"})

    assert (answered.display_name, answered.note, answered.discoverable) == ("Alice",
                                                                             "<p>Lead <strong>Engineer</strong></p>",
                                                                             True)
    assert (answered.source or {}).get("note") == "Lead **Engineer**"
    assert (answered.source or {}).get("privacy") == "private"
    assert answered.fields == account().fields


def test_the_answer_shows_saved_fields_and_resume():
    resume = {**recorded_resume(), "skills": [{"name": "Rust"}]}

    answered = profile.answered(account(),
                                {"fields": [{"name": "Code", "value": "https://code.example"}],
                                 "profed_resume": resume},
                                {})

    assert answered.fields == [{"name": "Code", "value": "https://code.example", "verified_at": None}]
    assert answered.resume == Resume.model_validate({**resume,
                                                     "experience": [{"name": "Engineer",
                                                                     "organization": "Example AG",
                                                                     "description": "<p>Built <em>things</em></p>"}]})
    assert (answered.source or {}).get("profed_resume") == resume


def test_an_unchanged_field_keeps_its_verification():
    verified = account().model_copy(update={"fields": [{"name": "Web",
                                                        "value": "https://alice.example",
                                                        "verified_at": "2026-12-01T00:00:00Z"}]})

    answered = profile.answered(verified, {"fields": [{"name": "Web", "value": "https://alice.example"}]}, {})

    assert answered.fields == verified.fields

