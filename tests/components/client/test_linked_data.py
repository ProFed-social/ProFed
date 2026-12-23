# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import json

import pytest
from bs4 import BeautifulSoup

from profed.components.client.linked_data import employees, linked_data
from profed.components.client.templating import build_environment, standard_templates
from profed.models.mastodon import placeholder_avatar


@pytest.fixture(autouse=True)
def a_domain(monkeypatch):
    monkeypatch.setattr("profed.components.client.templating.domain", lambda: "example.com")


def relative(handle: str, name: str) -> dict:
    return {"uri": f"https://example.com/actors/{handle}",
            "id": handle,
            "acct": handle,
            "username": handle,
            "display_name": name,
            "avatar": None,
            "url": f"https://example.com/@{handle}"}


def place(name: str, country: str, headquarters=False) -> dict:
    return {"name": name,
            "street": "Werkstrasse 1",
            "postal_code": "8050",
            "locality": "Zürich",
            "region": None,
            "country": country,
            "headquarters": headquarters}


def facts(**changes) -> dict:
    return {"slogan": "Tools that last",
            "industry": {"code": "2593", "scheme": "ISIC Rev. 5", "name": "Hand tools"},
            "size": "11-50",
            "kind": "privately_held",
            "founded": 1998,
            "specialities": ["Hand tools", "Forging"],
            "languages": ["de", "en"],
            "locations": [place("Workshop", "CH"), place("Head office", "DE", headquarters=True)],
            "parent": relative("group", "ACME Group"),
            "children": [relative("forge", "ACME Forge")],
            **changes}


def account(**changes) -> dict:
    return {"id": "7",
            "username": "acme",
            "acct": "acme",
            "display_name": "ACME Tools",
            "url": "https://example.com/@acme",
            "note": "<p>We make <b>tools</b>.</p><p>Since 1998.</p>",
            "avatar": "https://example.com/media/acme.png",
            "header": "",
            "created_at": "2026-02-01T00:00:00+00:00",
            "statuses_count": 0,
            "following_count": 0,
            "followers_count": 0,
            "fields": [{"name": "Shop", "value": "https://shop.example"},
                       {"name": "Phone", "value": "+41 44 000 00 00"},
                       {"name": "Old", "value": "https://old.example", "state": "gone"}],
            **changes}


def organization(**changes) -> dict:
    return linked_data(account(organization=facts(**changes)))


def person(**changes) -> dict:
    return linked_data(account(**{"display_name": "Alice",
                                  "url": "https://example.com/@alice",
                                  "organization": None,
                                  **changes}))


def resume(**changes) -> dict:
    return {"experience": [{"name": "Engineer", "organization": "ACME", "start": "2020"},
                           {"name": "Intern", "organization": "Old Co", "start": "2016", "end": "2019"},
                           {"name": "Advisor", "organization": "ACME", "start": "2022"},
                           {"name": "Freelance", "start": "2021"}],
            "education": [{"name": "Computer Science", "organization": "TU Clausthal"},
                          {"name": "Mathematics", "organization": "Uni Ulm"},
                          {"name": "Thesis", "organization": "TU Clausthal"},
                          {"name": "Self-study"}],
            "projects": [],
            "skills": [{"name": "Python"}, {"name": "C++"}],
            **changes}


def test_an_organization_is_described_as_one():
    assert {key: organization()[key] for key in ("@context", "@type", "name", "url", "logo")} == {
        "@context": "https://schema.org",
        "@type": "Organization",
        "name": "ACME Tools",
        "url": "https://example.com/@acme",
        "logo": "https://example.com/media/acme.png"}


def test_the_description_is_plain_text():
    assert organization()["description"] == "We make tools. Since 1998."


def test_the_slogan_and_the_founding_are_kept():
    assert (organization()["slogan"], organization()["foundingDate"]) == ("Tools that last", "1998")


def test_the_specialities_and_languages_are_known():
    assert (organization()["knowsAbout"], organization()["knowsLanguage"]) == (["Hand tools", "Forging"], ["de", "en"])


def test_the_headquarters_is_the_address():
    assert organization()["address"] == {"@type": "PostalAddress",
                                         "streetAddress": "Werkstrasse 1",
                                         "postalCode": "8050",
                                         "addressLocality": "Zürich",
                                         "addressCountry": "DE"}


def test_every_location_is_a_place():
    assert [(entry["@type"], entry["name"], entry["address"]["addressCountry"])
            for entry in organization()["location"]] == [("Place", "Workshop", "CH"), ("Place", "Head office", "DE")]


def test_a_place_without_an_address_is_only_named():
    places = organization(locations=[{"name": "Lab", "headquarters": True}])["location"]

    assert places == [{"@type": "Place", "name": "Lab"}]


def test_a_headquarters_without_an_address_is_no_address():
    assert "address" not in organization(locations=[{"name": "Lab", "headquarters": True}])


def test_without_a_headquarters_there_is_no_address():
    assert "address" not in organization(locations=[place("Workshop", "CH")])


def test_the_links_are_the_same_as():
    assert organization()["sameAs"] == ["https://shop.example"]


def contacts_of(*fields, **changes) -> dict:
    described = linked_data(account(fields=[{"name": name, "value": value} for name, value in fields], **changes))
    return {key: described[key] for key in ("email", "telephone", "faxNumber", "sameAs") if key in described}


@pytest.mark.parametrize("changes", ({"organization": facts()}, {"organization": None}), ids=("organization", "person"))
def test_mail_telephone_and_fax_are_named(changes):
    assert contacts_of(("Mail", "info@acme.example"),
                       ("Phone", "+41 44 123 45 67"),
                       ("Fax", "+41 44 123 45 68"),
                       ("Web", "https://acme.example"),
                       **changes) == {"email": "info@acme.example",
                                      "telephone": "+41 44 123 45 67",
                                      "faxNumber": "+41 44 123 45 68",
                                      "sameAs": ["https://acme.example"]}


def test_several_contacts_of_a_kind_are_listed_once_each():
    assert contacts_of(("Phone", "+41 44 123 45 67"),
                       ("Signal", "+41 79 123 45 67"),
                       ("Office", "+41 44 123 45 67")) == {"telephone": ["+41 44 123 45 67", "+41 79 123 45 67"]}


def test_a_contact_is_read_from_the_markup_of_other_servers():
    assert contacts_of(("Mail", '<a href="mailto:info@acme.example">info@acme.example</a>')) == {
        "email": "info@acme.example"}


def test_an_address_that_is_no_mail_is_not_named_as_one():
    assert contacts_of(("XMPP", "info@acme.example"), ("PayPal", "pay@acme.example"), ("Motto", "Be kind")) == {}


def test_the_relatives_are_organizations():
    assert (organization()["parentOrganization"], organization()["subOrganization"]) == (
        {"@type": "Organization", "name": "ACME Group", "url": "https://example.com/@group"},
        [{"@type": "Organization", "name": "ACME Forge", "url": "https://example.com/@forge"}])


def test_a_relative_without_a_url_gets_its_profile_here():
    assert organization(parent={**relative("group", ""), "url": None})["parentOrganization"] == {
        "@type": "Organization", "name": "group", "url": "https://example.com/@group"}


def test_bare_facts_leave_out_what_is_unknown():
    assert set(linked_data(account(note="",
                                   avatar=placeholder_avatar(),
                                   fields=[],
                                   organization=facts(slogan=None,
                                                      industry=None,
                                                      size=None,
                                                      kind=None,
                                                      founded=None,
                                                      specialities=[],
                                                      languages=[],
                                                      locations=[],
                                                      parent=None,
                                                      children=[])))) == {"@context", "@type", "name", "url"}


def test_a_range_of_employees_has_both_ends():
    assert employees("11-50") == {"@type": "QuantitativeValue", "minValue": 11, "maxValue": 50}


def test_an_open_range_of_employees_has_a_lower_end():
    assert employees("10001+") == {"@type": "QuantitativeValue", "minValue": 10001}


def test_a_single_employee_bounds_both_ends():
    assert employees("1") == {"@type": "QuantitativeValue", "minValue": 1, "maxValue": 1}


def test_an_unreadable_size_is_left_out():
    assert [employees(size) for size in (None, "", "many", "5-", "-5")] == [None] * 5


def test_the_size_reaches_the_organization():
    assert organization()["numberOfEmployees"] == {"@type": "QuantitativeValue", "minValue": 11, "maxValue": 50}


def test_a_person_is_described_as_one():
    assert {key: person()[key] for key in ("@context", "@type", "name", "url", "image", "description", "sameAs")} == {
        "@context": "https://schema.org",
        "@type": "Person",
        "name": "Alice",
        "url": "https://example.com/@alice",
        "image": "https://example.com/media/acme.png",
        "description": "We make tools. Since 1998.",
        "sameAs": ["https://shop.example"]}


def test_a_person_without_a_display_name_is_named_by_the_username():
    assert person(display_name="")["name"] == "acme"


def test_the_skills_are_known():
    assert person(resume=resume())["knowsAbout"] == ["Python", "C++"]


def test_the_schools_are_alumni_once_each():
    assert person(resume=resume())["alumniOf"] == [{"@type": "EducationalOrganization", "name": "TU Clausthal"},
                                                   {"@type": "EducationalOrganization", "name": "Uni Ulm"}]


def test_only_open_jobs_are_employers_once_each():
    assert person(resume=resume())["worksFor"] == [{"@type": "Organization", "name": "ACME"}]


def test_a_person_without_a_resume_has_no_career():
    assert {"knowsAbout", "alumniOf", "worksFor"} & set(person()) == set()


def test_a_bare_person_keeps_only_what_is_known():
    bare = person(note=None,
                  avatar=placeholder_avatar(),
                  fields=None,
                  resume=resume(experience=[], education=[], skills=[]))

    assert set(bare) == {"@context", "@type", "name", "url"}


def scripts(account: dict) -> list:
    shown = BeautifulSoup(build_environment(standard_templates(), None).get_template("profile.html").render(
        account=account, statuses=[], handle=account["acct"], linked=linked_data(account)), "html.parser")
    return [json.loads(script.get_text()) for script in shown.select("script[type='application/ld+json']")]


def test_the_page_carries_the_description():
    assert scripts(account(organization=facts())) == [linked_data(account(organization=facts()))]


def test_markup_in_the_description_cannot_end_the_script():
    shown = build_environment(standard_templates(), None).get_template("profile.html").render(
        account=account(), statuses=[], handle="acme", linked={"name": "</script><script>alert(1)</script>"})

    assert "</script><script>" not in shown


def test_a_page_without_a_description_has_no_script():
    shown = BeautifulSoup(build_environment(standard_templates(), None).get_template("profile.html").render(
        account=account(), statuses=[], handle="acme"), "html.parser")

    assert shown.select("script[type='application/ld+json']") == []

