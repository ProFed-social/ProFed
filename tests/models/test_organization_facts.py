# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest

from profed.models.activity_pub import Organization
from profed.models.mastodon import Account
from profed.models.organization_facts import OrganizationFacts, facts_of

from _fakes import configured


@pytest.fixture(autouse=True)
def instance():
    with configured({"profed": {"run": ""}, "web_server": {"domain": "profed.example"}}):
        yield


def place(**details):
    return {"name": None,
            "street": None,
            "postal_code": None,
            "locality": None,
            "region": None,
            "country": None,
            "headquarters": False,
            **details}


def lab(**more):
    return place(**{"name": "Lab", "locality": "Bern", "country": "CH", **more})


def office(**more):
    return place(**{"name": "Head office",
                    "street": "Edisonstrasse 5",
                    "postal_code": "8050",
                    "locality": "Zürich",
                    "country": "CH",
                    "headquarters": True,
                    **more})


def profile():
    return {"name": "AMCE Solutions",
            "slogan": "We make things",
            "industry": "6211",
            "size": "51-200",
            "kind": "privately_held",
            "founded": 2019,
            "specialities": ["Python", "C++"],
            "languages": ["en", "de"],
            "locations": [lab(), office()]}


def our(handle="press.amce_", **relatives):
    return Organization.from_profile("5e3b_",
                                     handle,
                                     profile(),
                                     "PUBLIC KEY",
                                     "2026-12-19T10:00:00+00:00",
                                     **relatives).model_dump(by_alias=True, exclude_none=True)


def facts_from(actor: dict) -> OrganizationFacts:
    found = facts_of(actor)
    assert found is not None
    return found


def shown(actor):
    return facts_from(actor).model_dump()


def test_only_organizations_have_facts():
    assert (facts_of({"type": "Person"}), facts_of({})) == (None, None)


def test_an_organization_without_details_has_empty_facts():
    assert shown({"type": "Organization"}) == {"slogan": None,
                                               "industry": None,
                                               "size": None,
                                               "kind": None,
                                               "founded": None,
                                               "specialities": [],
                                               "languages": [],
                                               "locations": [],
                                               "parent": None,
                                               "children": []}


def test_our_own_document_gives_back_the_profile():
    facts = shown(our())

    assert {key: facts[key] for key in ("slogan", "size", "kind", "founded", "specialities", "languages")} == {
        "slogan": "We make things",
        "size": "51-200",
        "kind": "privately_held",
        "founded": 2019,
        "specialities": ["Python", "C++"],
        "languages": ["en", "de"]}
    assert facts["industry"] == {"code": "6211",
                                 "scheme": "ISIC Rev. 5",
                                 "name": ("Development of video games, video game software, and video game software "
                                          "tools")}
    assert facts["locations"] == [lab(), office()]


def test_relatives_are_kept_as_declared_actor_uris():
    facts = shown(our(parent="amce_", children=("web.press.amce_",)))

    assert (facts["parent"]["uri"], [child["uri"] for child in facts["children"]]) == (
        "https://profed.example/actors/amce_", ["https://profed.example/actors/web.press.amce_"])
    assert facts["parent"]["acct"] is None


@pytest.mark.parametrize("quantity, size", [({"minValue": 1, "maxValue": 1}, "1"),
                                            ({"minValue": 11, "maxValue": 50}, "11-50"),
                                            ({"minValue": 10001}, "10001+"),
                                            ({"maxValue": 10}, None),
                                            ({"minValue": True}, None),
                                            ("many", None)])
def test_the_number_of_employees_becomes_a_size(quantity, size):
    assert facts_from({"type": "Organization", "numberOfEmployees": quantity}).size == size


@pytest.mark.parametrize("date, year", [("2019", 2019),
                                        ("2019-05-01", 2019),
                                        (1998, 1998),
                                        ("soon", None),
                                        (True, None)])
def test_the_founding_date_becomes_a_year(date, year):
    assert facts_from({"type": "Organization", "foundingDate": date}).founded == year


def test_relatives_may_be_plain_uris_or_single_objects():
    facts = facts_from({"type": "Organization",
                        "parentOrganization": "https://remote.example/actors/acme",
                        "subOrganization": {"id": "https://remote.example/actors/press"}})

    assert (facts.model_dump()["parent"]["uri"], [child.uri for child in facts.children]) == (
        "https://remote.example/actors/acme", ["https://remote.example/actors/press"])


def test_what_is_no_uri_is_no_relative():
    facts = facts_from({"type": "Organization",
                        "parentOrganization": "ACME",
                        "subOrganization": [{"name": "Press"}, 7]})

    assert (facts.parent, facts.children) == (None, [])


def test_odd_values_from_elsewhere_are_left_out():
    facts = facts_from({"type": "Organization",
                        "slogan": {"@value": "Hi"},
                        "industry": "6211",
                        "knowsAbout": ["Python", {"name": "Go"}, ""],
                        "knowsLanguage": "en",
                        "location": [{"type": "Place", "name": "Lab", "address": "Bern"}, "Zürich"]})

    assert (facts.slogan, facts.industry, facts.specialities, facts.languages) == (None, None, ["Python"], ["en"])
    assert [location.model_dump() for location in facts.locations] == [lab(locality=None, country=None)]


def test_a_single_place_is_a_list_of_one():
    facts = facts_from({"type": "Organization", "location": {"type": "Place", "name": "Lab"}})

    assert [location.name for location in facts.locations] == ["Lab"]


def test_a_headquarters_without_a_place_becomes_one():
    facts = facts_from({"type": "Organization",
                        "address": {"type": "PostalAddress", "addressLocality": "Zürich", "addressCountry": "CH"}})

    assert [location.model_dump() for location in facts.locations] == [office(name=None, street=None, postal_code=None)]


def test_without_an_address_no_place_is_the_headquarters():
    facts = facts_from({"type": "Organization", "location": [{"name": "Lab"}, {"name": "Shop"}]})

    assert [location.headquarters for location in facts.locations] == [False, False]


def test_only_the_first_place_at_the_headquarters_is_marked():
    address = {"type": "PostalAddress", "addressLocality": "Zürich"}
    facts = facts_from({"type": "Organization",
                        "address": address,
                        "location": [{"name": "A", "address": address}, {"name": "B", "address": address}]})

    assert [location.headquarters for location in facts.locations] == [True, False]


def test_an_account_of_an_organization_carries_its_facts():
    account = Account.from_actor(our(), acct="press.amce_@profed.example", uri="u", url="u")

    assert account.organization is not None and account.organization.slogan == "We make things"


def test_an_account_of_a_person_has_no_organization():
    account = Account.from_actor({"type": "Person", "name": "Alice"}, acct="alice@x.example", uri="u", url="u")

    assert account.organization is None

