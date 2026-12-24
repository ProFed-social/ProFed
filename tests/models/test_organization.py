# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest

from profed.models.activity_pub import Organization
from profed.models.activity_pub.organization import employees, place, postal_address

from _fakes import configured


@pytest.fixture(autouse=True)
def instance():
    with configured({"profed": {"run": ""}, "web_server": {"domain": "profed.example"}}):
        yield


def zurich(**more):
    return {"name": "Head office",
            "street": "Edisonstrasse 5",
            "postal_code": "8050",
            "locality": "Zürich",
            "region": None,
            "country": "CH",
            **more}


def document(profile=None, key: str | None = "PUBLIC KEY", handle: str = "amce_", **relatives):
    return Organization.from_profile("4f2a_",
                                     handle,
                                     profile or {},
                                     key,
                                     "2026-12-19T10:00:00+00:00",
                                     **relatives).model_dump(by_alias=True, exclude_none=True)


def test_an_organization_is_an_actor_of_its_own_type():
    shown = document({"name": "AMCE Solutions", "summary": "<p>Things</p>"})

    assert {key: shown[key] for key in ("id", "type", "url", "preferredUsername", "name", "summary", "published")} == {
        "id": "https://profed.example/actors/4f2a_",
        "type": "Organization",
        "url": "https://profed.example/@amce_",
        "preferredUsername": "amce_",
        "name": "AMCE Solutions",
        "summary": "<p>Things</p>",
        "published": "2026-12-19T10:00:00+00:00"}


def test_an_organization_has_the_endpoints_and_key_of_an_actor():
    shown = document()

    assert (shown["inbox"], shown["outbox"], shown["followers"]) == ("https://profed.example/actors/4f2a_/inbox",
                                                                     "https://profed.example/actors/4f2a_/outbox",
                                                                     "https://profed.example/actors/4f2a_/followers")
    assert shown["publicKey"] == {"id": "https://profed.example/actors/4f2a_#main-key",
                                  "type": "Key",
                                  "owner": "https://profed.example/actors/4f2a_",
                                  "publicKeyPem": "PUBLIC KEY"}


def test_another_handle_changes_the_name_and_the_page_but_no_address():
    before, after = document(handle="amce_"), document(handle="acme_")

    assert {key for key in before if before[key] != after[key]} == {"preferredUsername", "url"}


def test_a_fresh_organization_says_nothing_it_does_not_know():
    assert set(document(key=None)) == {"@context",
                                       "id",
                                       "type",
                                       "url",
                                       "preferredUsername",
                                       "inbox",
                                       "outbox",
                                       "followers",
                                       "published"}


def test_the_fields_become_property_values():
    assert document({"fields": [{"name": "Website", "value": "https://amce.example"}]})["attachment"] == [
        {"type": "PropertyValue", "name": "Website", "value": "https://amce.example"}]


def test_the_profile_speaks_schema_org():
    shown = document({"slogan": "We make things",
                      "size": "51-200",
                      "founded": 998,
                      "specialities": ["Welding", "Statics"],
                      "languages": ["en", "de"],
                      "kind": "privately_held"})

    assert {key: shown[key] for key in ("slogan",
                                        "numberOfEmployees",
                                        "foundingDate",
                                        "knowsAbout",
                                        "knowsLanguage",
                                        "classification")} == {
        "slogan": "We make things",
        "numberOfEmployees": {"type": "QuantitativeValue", "minValue": 51, "maxValue": 200},
        "foundingDate": "0998",
        "knowsAbout": ["Welding", "Statics"],
        "knowsLanguage": ["en", "de"],
        "classification": "privately_held"}


@pytest.mark.parametrize("size, expected", [("1", {"minValue": 1, "maxValue": 1}),
                                            ("10001+", {"minValue": 10001}),
                                            ("2-10", {"minValue": 2, "maxValue": 10})])
def test_the_size_is_a_range_of_employees(size, expected):
    assert employees(size) == {"type": "QuantitativeValue", **expected}


def test_the_industry_names_its_code_and_scheme():
    assert document({"industry": "0111"})["industry"] == {
        "code": "0111",
        "scheme": "ISIC Rev. 5",
        "name": "Growing of cereals (except rice), leguminous crops and oil seeds"}


def test_an_unknown_industry_is_left_out():
    assert "industry" not in document({"industry": "9999"})


def test_an_address_uses_the_names_of_schema_org():
    assert postal_address(zurich()) == {"type": "PostalAddress",
                                        "streetAddress": "Edisonstrasse 5",
                                        "postalCode": "8050",
                                        "addressLocality": "Zürich",
                                        "addressCountry": "CH"}


def test_a_place_carries_its_name_and_address():
    assert place(zurich()) == {"type": "Place", "name": "Head office", "address": postal_address(zurich())}


def test_a_place_without_a_name_is_only_an_address():
    assert place(zurich(name=None)) == {"type": "Place", "address": postal_address(zurich())}


def test_the_headquarters_is_the_address_of_one_of_the_places():
    shown = document({"locations": [zurich(name="Lab", locality="Basel"), zurich(headquarters=True)]})

    assert shown["address"] == postal_address(zurich())
    assert shown["address"] == shown["location"][1]["address"]
    assert [location["name"] for location in shown["location"]] == ["Lab", "Head office"]


def test_without_headquarters_there_is_no_address():
    assert "address" not in document({"locations": [zurich()]})


def test_the_context_names_every_term_it_uses():
    context = document()["@context"]
    terms = {term for part in context if isinstance(part, dict) for term in part}

    assert context[0] == "https://www.w3.org/ns/activitystreams"
    assert {"slogan",
            "numberOfEmployees",
            "foundingDate",
            "knowsAbout",
            "knowsLanguage",
            "address",
            "streetAddress",
            "postalCode",
            "addressLocality",
            "addressRegion",
            "addressCountry",
            "classification",
            "industry",
            "PropertyValue",
            "value",
            "parentOrganization",
            "subOrganization"} <= terms


def test_the_relatives_are_terms_of_schema_org():
    context = document()["@context"]
    terms = {term: meaning for part in context if isinstance(part, dict) for term, meaning in part.items()}

    assert (terms["parentOrganization"], terms["subOrganization"]) == ("schema:parentOrganization",
                                                                       "schema:subOrganization")


def test_a_suborganization_refers_to_the_actor_of_its_parent():
    assert document(handle="press.amce_", parent="5e3b_")["parentOrganization"] == {
        "type": "Organization",
        "id": "https://profed.example/actors/5e3b_"}


def test_an_organization_refers_to_the_actors_of_its_direct_children():
    assert document(children=("5e3b_", "6d4c_"))["subOrganization"] == [
        {"type": "Organization", "id": "https://profed.example/actors/5e3b_"},
        {"type": "Organization", "id": "https://profed.example/actors/6d4c_"}]


def test_a_root_without_children_has_no_relatives():
    shown = document(parent=None, children=())

    assert "parentOrganization" not in shown and "subOrganization" not in shown


def pictured(variants: list[str]) -> dict:
    return document({"avatar": {"media_id": "m1", "variants": variants},
                     "header": {"media_id": "m2", "variants": variants}})


def test_the_images_are_the_originals_until_they_are_scaled(fake_media_storage):
    shown = pictured([])

    assert shown["icon"] == {"type": "Image", "url": "https://fake.example.com/m1"}
    assert shown["image"] == {"type": "Image", "url": "https://fake.example.com/m2"}


def test_the_images_are_the_scaled_ones_once_they_exist(fake_media_storage):
    shown = pictured(["large", "wide"])

    assert (shown["icon"]["url"], shown["image"]["url"]) == ("https://fake.example.com/m1_large",
                                                             "https://fake.example.com/m2_wide")


def test_a_removed_image_is_left_out():
    assert not {"icon", "image"} & document({"avatar": None, "header": None}).keys()

