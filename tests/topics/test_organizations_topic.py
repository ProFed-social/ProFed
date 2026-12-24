# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest

from profed.topics.organizations_topic import naming, topic, validate_organizations_event


def founded(**changes):
    return {"by": "alice",
            "segment": "amce",
            "owner": {"user": "alice"},
            "name": "AMCE Solutions",
            "public_key_pem": "PUBLIC",
            "private_key_pem": "PRIVATE",
            **changes}


def test_the_topic_is_called_organizations():
    assert topic["name"] == "organizations"


def test_the_topic_declares_its_verbs():
    assert topic["verbs"] == {"founded",
                              "renamed",
                              "profile_edited",
                              "image_scaled",
                              "role_granted",
                              "role_revoked",
                              "transfer_offered",
                              "transfer_withdrawn",
                              "transfer_declined",
                              "transfer_accepted",
                              "admin_configured",
                              "deleted"}


def test_an_unknown_verb_is_dropped():
    assert validate_organizations_event("moved", {"by": "alice"}) is None


def test_a_founding_by_a_user_is_kept():
    assert validate_organizations_event("founded", founded()) == founded()


def test_a_suborganization_is_owned_by_its_parent():
    payload = founded(segment="press", owner={"organization": "4f1c"})

    assert validate_organizations_event("founded", payload) == payload


@pytest.mark.parametrize("owner", [{}, {"user": "alice", "organization": "4f1c"}, {"user": ""}, {"group": "x"}])
def test_a_founding_needs_exactly_one_owner(owner):
    assert validate_organizations_event("founded", founded(owner=owner)) is None


@pytest.mark.parametrize("segment", ["amce_", "Amce", "press.amce", "", "a b"])
def test_a_founding_and_a_renaming_need_a_part_of_a_handle(segment):
    assert validate_organizations_event("founded", founded(segment=segment)) is None
    assert validate_organizations_event("renamed", {"by": "alice", "segment": segment}) is None


@pytest.mark.parametrize("payload", [{"by": "alice", "segment": "acme"},
                                     {"by": "alice", "segment": "press", "parent": "4f1c"}])
def test_a_renaming_is_kept(payload):
    assert validate_organizations_event("renamed", payload) == payload


@pytest.mark.parametrize("payload", [{"segment": "acme"},
                                     {"by": "alice"},
                                     {"by": "alice", "segment": "acme", "parent": ""},
                                     {"by": "alice", "segment": "acme", "handle": "acme_"}])
def test_a_renaming_needs_its_parts_and_nothing_else(payload):
    assert validate_organizations_event("renamed", payload) is None


@pytest.mark.parametrize("missing", ["by", "segment", "owner", "public_key_pem", "private_key_pem"])
def test_a_founding_needs_its_parts(missing):
    assert validate_organizations_event("founded", {key: value
                                                    for key, value in founded().items()
                                                    if key != missing}) is None


def test_a_founding_without_name_is_kept():
    payload = {key: value for key, value in founded().items() if key != "name"}

    assert validate_organizations_event("founded", payload) == payload


def test_a_profile_edit_keeps_only_what_changed():
    payload = {"by": "alice", "profile": {"slogan": "We make things", "industry": "C"}}

    assert validate_organizations_event("profile_edited", payload) == payload


def test_a_profile_edit_can_clear_a_value():
    payload = {"by": "alice", "profile": {"industry": None, "specialities": []}}

    assert validate_organizations_event("profile_edited", payload) == payload


def test_a_profile_edit_carries_locations():
    payload = {"by": "alice", "profile": {"locations": [{"locality": "Zürich", "country": "CH", "headquarters": True}]}}

    assert validate_organizations_event("profile_edited", payload) == {
        "by": "alice",
        "profile": {"locations": [{"name": None,
                                   "street": None,
                                   "postal_code": None,
                                   "locality": "Zürich",
                                   "region": None,
                                   "country": "CH",
                                   "headquarters": True}]}}


@pytest.mark.parametrize("credit", [True, False])
def test_a_profile_edit_can_switch_crediting_members(credit):
    payload = {"by": "alice", "profile": {"credit_members": credit}}

    assert validate_organizations_event("profile_edited", payload) == payload


@pytest.mark.parametrize("profile", [{},
                                     {"motto": "x"},
                                     {"credit_members": "maybe"},
                                     {"industry": "6201"},
                                     {"size": "12"},
                                     {"kind": "cartel"},
                                     {"founded": 0},
                                     {"languages": ["xx"]},
                                     {"fields": [{"name": "Website"}]},
                                     {"locations": [{"headquarters": True}, {"headquarters": True}]}])
def test_a_profile_edit_with_bad_content_is_dropped(profile):
    assert validate_organizations_event("profile_edited", {"by": "alice", "profile": profile}) is None


@pytest.mark.parametrize("verb", ["role_granted", "role_revoked"])
@pytest.mark.parametrize("role", ["manager", "member"])
def test_roles_name_a_user_and_a_role(verb, role):
    payload = {"by": "alice", "user": "bob", "role": role}

    assert validate_organizations_event(verb, payload) == payload


@pytest.mark.parametrize("payload", [{"by": "alice", "user": "bob", "role": "owner"},
                                     {"by": "alice", "user": "", "role": "member"},
                                     {"by": "alice", "role": "member"}])
def test_roles_with_bad_content_are_dropped(payload):
    assert validate_organizations_event("role_granted", payload) is None


def test_a_transfer_offer_names_its_recipient():
    payload = {"by": "alice", "offer": "o1", "to": {"user": "bob"}}

    assert validate_organizations_event("transfer_offered", payload) == payload


def test_a_transfer_is_offered_to_an_organization_as_well():
    payload = {"by": "alice", "offer": "o1", "to": {"organization": "4f1c"}}

    assert validate_organizations_event("transfer_offered", payload) == payload


@pytest.mark.parametrize("recipient", [{}, {"user": "bob", "organization": "4f1c"}, {"user": ""}, "bob"])
def test_a_transfer_offer_needs_exactly_one_recipient(recipient):
    assert validate_organizations_event("transfer_offered", {"by": "alice", "offer": "o1", "to": recipient}) is None


@pytest.mark.parametrize("verb", ["transfer_withdrawn", "transfer_declined"])
def test_a_transfer_is_closed_by_naming_its_offer(verb):
    assert validate_organizations_event(verb, {"by": "bob", "offer": "o1"}) == {"by": "bob", "offer": "o1"}


def accepted(**changes):
    return {"by": "bob", "offer": "o1", "initiator": "mia", "to": {"user": "bob"}, **changes}


@pytest.mark.parametrize("payload", [accepted(),
                                     accepted(segment="acme"),
                                     accepted(to={"organization": "4f1c"}, segment="acme")])
def test_an_accepted_transfer_names_who_started_it_and_where_it_leads(payload):
    assert validate_organizations_event("transfer_accepted", payload) == payload


@pytest.mark.parametrize("payload", [accepted(to={"organization": "4f1c"}),
                                     accepted(segment="acme_"),
                                     accepted(to={}),
                                     {key: value for key, value in accepted().items() if key != "to"}])
def test_an_accepted_transfer_without_a_place_is_dropped(payload):
    assert validate_organizations_event("transfer_accepted", payload) is None


@pytest.mark.parametrize("initiator", [None, ""])
def test_an_acceptance_without_initiator_is_dropped(initiator):
    payload = {key: value for key, value in accepted(initiator=initiator).items() if value is not None}

    assert validate_organizations_event("transfer_accepted", payload) is None


def test_the_configured_admin_takes_over():
    assert validate_organizations_event("admin_configured", {"admin": "root"}) == {"admin": "root"}


@pytest.mark.parametrize("payload", [{}, {"admin": ""}, {"admin": "root", "by": "root"}])
def test_a_malformed_admin_configuration_is_dropped(payload):
    assert validate_organizations_event("admin_configured", payload) is None


def test_a_closing_without_offer_is_dropped():
    assert validate_organizations_event("transfer_accepted", {"by": "bob"}) is None


def test_a_deletion_names_who_deleted():
    assert validate_organizations_event("deleted", {"by": "alice"}) == {"by": "alice"}


@pytest.mark.parametrize("verb, payload", [("founded", founded(by="")),
                                           ("profile_edited", {"by": "", "profile": {"slogan": "x"}}),
                                           ("role_granted", {"by": "", "user": "bob", "role": "member"}),
                                           ("transfer_offered", {"by": "", "offer": "o1", "to": {"user": "bob"}}),
                                           ("transfer_accepted", accepted(by="")),
                                           ("deleted", {"by": ""})])
def test_every_event_says_who_acted(verb, payload):
    assert validate_organizations_event(verb, payload) is None


def test_a_payload_that_is_no_object_is_dropped():
    assert validate_organizations_event("deleted", ["alice"]) is None


def test_two_requests_for_the_same_name_collide():
    assert naming("amce") == naming("amce", None, 0)
    assert naming("press", "o1", 2) == naming("press", "o1", 2)


@pytest.mark.parametrize("other", [naming("acme"), naming("amce", "o1"), naming("amce", None, 1)])
def test_another_name_parent_or_turn_does_not_collide(other):
    assert naming("amce") != other

