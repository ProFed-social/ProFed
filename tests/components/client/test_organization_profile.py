# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import mf2py
import pytest
from bs4 import BeautifulSoup

from profed.components.client.templating import build_environment, standard_templates
from profed.models.mastodon import placeholder_avatar


@pytest.fixture(autouse=True)
def a_domain(monkeypatch):
    monkeypatch.setattr("profed.components.client.templating.domain", lambda: "example.com")


def one(node, selector: str):
    [found] = node.select(selector)
    return found


def relative(handle: str, name: str, avatar=None) -> dict:
    return {"uri": f"https://example.com/actors/{handle}",
            "id": handle,
            "acct": handle,
            "username": handle,
            "display_name": name,
            "avatar": avatar,
            "url": f"https://example.com/@{handle}"}


def place(name: str, country: str, headquarters=False) -> dict:
    return {"name": name,
            "street": "Werkstrasse 1",
            "postal_code": "8050",
            "locality": "Zürich",
            "region": "ZH",
            "country": country,
            "headquarters": headquarters}


def facts(**changes) -> dict:
    return {"slogan": "Tools that last",
            "industry": {"code": "2593",
                         "scheme": "ISIC Rev. 5",
                         "name": "Manufacture of cutlery, hand tools and general hardware"},
            "size": "11-50",
            "kind": "privately_held",
            "founded": 1998,
            "specialities": ["Hand tools", "Forging"],
            "languages": ["de", "en"],
            "locations": [place("Workshop", "CH"), place("Head office", "DE", headquarters=True)],
            "parent": relative("group", "ACME Group", "https://example.com/media/group.png"),
            "children": [relative("forge", "ACME Forge"), relative("shop", "ACME Shop")],
            **changes}


def organization(**changes) -> dict:
    return {"id": "7",
            "username": "acme",
            "acct": "acme",
            "display_name": "ACME Tools",
            "url": "https://example.com/@acme",
            "note": "<p>We make tools.</p>",
            "avatar": "https://example.com/media/acme.png",
            "header": "https://example.com/media/acme-header.png",
            "created_at": "2026-02-01T00:00:00+00:00",
            "statuses_count": 0,
            "following_count": 0,
            "followers_count": 0,
            "fields": [],
            "organization": facts(**changes)}


def labels() -> dict:
    return {"countries": {"CH": "Switzerland", "DE": "Germany"},
            "languages": {"de": "German", "en": "English"},
            "sizes": {"11-50": "11–50 employees"},
            "kinds": {"privately_held": "Privately held"}}


def template():
    return build_environment(standard_templates(), None).get_template("profile.html")


def rendered(account: dict, **context) -> str:
    return template().render(account=account, statuses=[], handle=account["acct"], labels=labels(), **context)


def page(account: dict, **context) -> BeautifulSoup:
    return BeautifulSoup(rendered(account, **context), "html.parser")


def texts(shown: BeautifulSoup, selector: str) -> list[str]:
    return [node.get_text() for node in shown.select(selector)]


def faces(cards: list[dict]) -> list[tuple]:
    return [(card["properties"]["name"], card["properties"]["org"], card["properties"]["url"]) for card in cards]


def items(account: dict) -> list[dict]:
    parsed = mf2py.parse(doc=rendered(account))
    assert isinstance(parsed, dict)
    return parsed["items"]


def card(account: dict) -> dict:
    [found] = [item for item in items(account) if "h-card" in item["type"]]
    return found["properties"]


@pytest.fixture
def shown() -> dict:
    return card(organization())


def test_an_organization_page_carries_no_resume():
    assert [item["type"] for item in items(organization())] == [["h-card"], ["h-feed"]]


def test_the_name_is_also_the_organization(shown):
    assert (shown["name"], shown["org"]) == (["ACME Tools"], ["ACME Tools"])


def test_the_name_and_the_organization_share_one_element():
    assert one(page(organization()), "h1.p-name.p-org").get_text() == "ACME Tools"


def test_a_local_handle_is_qualified_with_the_domain(shown):
    assert shown["nickname"] == ["acme@example.com"]


def test_a_remote_handle_keeps_its_own_domain():
    assert card({**organization(), "acct": "acme@tools.example"})["nickname"] == ["acme@tools.example"]


def test_the_profile_url_is_url_and_uid(shown):
    assert (shown["url"], shown["uid"]) == (["https://example.com/@acme"], ["https://example.com/@acme"])


def test_the_avatar_is_only_the_logo(shown):
    assert ([logo["value"] for logo in shown["logo"]], "photo" in shown) == (["https://example.com/media/acme.png"],
                                                                             False)


def test_the_banner_has_no_class():
    assert one(page(organization()), "img.header")["class"] == ["header"]


def test_a_placeholder_avatar_is_no_logo():
    assert "logo" not in card({**organization(), "avatar": placeholder_avatar()})


def test_the_about_text_is_the_note(shown):
    assert shown["note"] == ["We make tools."]


def test_the_slogan_follows_the_name():
    assert one(page(organization()), ".identity .p-x-slogan").get_text() == "Tools that last"


def test_the_slogan_is_an_own_property(shown):
    assert shown["x-slogan"] == ["Tools that last"]


def test_the_industry_is_a_nested_object(shown):
    [industry] = shown["x-industry"]

    assert (industry["type"], industry["properties"]) == (["h-x-industry"],
                                                          {"name": ["Manufacture of cutlery, hand tools and general "
                                                                    "hardware"],
                                                           "x-code": ["2593"],
                                                           "x-scheme": ["ISIC Rev. 5"]})


def test_the_size_carries_its_range_and_shows_its_label():
    shown = one(page(organization()), "data.p-x-number-of-employees")

    assert (shown["value"], shown.get_text()) == ("11-50", "11–50 employees")


def test_an_unknown_size_is_shown_as_a_number_of_employees():
    assert one(page(organization(size="5-9")), "data.p-x-number-of-employees").get_text() == "5-9 employees"


def test_the_kind_carries_its_code_and_shows_its_label():
    shown = one(page(organization()), "data.p-x-classification")

    assert (shown["value"], shown.get_text()) == ("privately_held", "Privately held")


def test_an_unknown_kind_is_shown_as_it_is():
    assert one(page(organization(kind="cooperative")), "data.p-x-classification").get_text() == "cooperative"


def test_the_founding_year_is_the_birthday(shown):
    assert shown["bday"] == ["1998"]


def test_the_specialities_are_categories(shown):
    assert shown["category"] == ["Hand tools", "Forging"]


def test_the_specialities_are_chips():
    assert texts(page(organization()), "ul.specialities li") == ["Hand tools", "Forging"]


def test_the_languages_carry_their_codes(shown):
    assert shown["x-knows-language"] == ["de", "en"]


def test_the_languages_show_their_names():
    assert texts(page(organization()), "data.p-x-knows-language") == ["German", "English"]


def test_an_unknown_language_shows_its_code():
    assert texts(page(organization(languages=["tlh"])), "data.p-x-knows-language") == ["tlh"]


def test_the_headquarters_comes_first(shown):
    assert [address["properties"]["name"] for address in shown["adr"]] == [["Head office"], ["Workshop"]]


def test_the_headquarters_is_marked(shown):
    assert [address["properties"]["name"] for address in shown["x-headquarters"]] == [["Head office"]]


def test_the_headquarters_is_labelled():
    labelled = [entry.select(".headquarters") != [] for entry in page(organization()).select(".locations li")]

    assert labelled == [True, False]


def test_a_location_is_an_address(shown):
    assert shown["adr"][0]["properties"] == {"name": ["Head office"],
                                             "street-address": ["Werkstrasse 1"],
                                             "postal-code": ["8050"],
                                             "locality": ["Zürich"],
                                             "region": ["ZH"],
                                             "country-name": ["Germany"]}


def test_a_country_without_a_name_is_shown_as_it_is():
    assert card(organization(locations=[place("Office", "Schweiz")]))["adr"][0]["properties"]["country-name"] == [
        "Schweiz"]


def test_a_location_shows_only_what_is_known():
    assert card(organization(locations=[{"locality": "Bern", "headquarters": True}]))["adr"][0]["properties"] == {
        "locality": ["Bern"]}


def test_the_parent_is_an_organization_card(shown):
    [parent] = shown["x-parent-organization"]

    assert (parent["type"], parent["properties"]["name"], parent["properties"]["org"]) == (["h-card"],
                                                                                           ["ACME Group"],
                                                                                           ["ACME Group"])


def test_the_parent_links_to_its_profile(shown):
    assert shown["x-parent-organization"][0]["properties"]["url"] == ["https://example.com/@group"]


def test_the_parent_shows_its_logo(shown):
    assert [logo["value"] for logo in shown["x-parent-organization"][0]["properties"]["logo"]] == [
        "https://example.com/media/group.png"]


def test_the_children_are_organization_cards(shown):
    assert faces(shown["x-sub-organization"]) == [(["ACME Forge"], ["ACME Forge"], ["https://example.com/@forge"]),
                                                  (["ACME Shop"], ["ACME Shop"], ["https://example.com/@shop"])]


def test_a_remote_relative_links_to_its_page_here():
    remote = {**relative("forge", "ACME Forge"), "acct": "forge@tools.example", "url": "https://tools.example/@forge"}

    assert card(organization(children=[remote]))["x-sub-organization"][0]["properties"]["url"] == [
        "https://example.com/@forge@tools.example"]


def test_a_relative_without_a_name_shows_its_username():
    nameless = {**relative("forge", ""), "display_name": None}

    assert card(organization(children=[nameless]))["x-sub-organization"][0]["properties"]["name"] == ["forge"]


def test_bare_facts_leave_no_empty_sections():
    bare = page(organization(slogan=None,
                             industry=None,
                             size=None,
                             kind=None,
                             founded=None,
                             specialities=[],
                             languages=[],
                             locations=[],
                             parent=None,
                             children=[]))

    assert bare.select(".p-x-slogan, .facts, .specialities, .locations, .relatives, .organization-profile h2") == []


def test_the_fields_are_shown():
    shown = page({**organization(), "fields": [{"name": "Shop", "value": "https://shop.example"}]})

    assert one(shown, ".fields dd a")["href"] == "https://shop.example"


def test_no_members_are_shown():
    assert "member" not in rendered(organization()).lower()


def test_acting_for_the_organization_links_to_its_editor():
    shown = page(organization(), current_acct="acme", acting="o7")

    assert one(shown, "a.edit-profile")["href"] == "/organizations/o7/edit"


def test_others_get_no_editor_link():
    assert page(organization(), current_acct="alice").select("a.edit-profile") == []


def test_an_own_organization_with_a_full_handle_is_not_elsewhere():
    assert page({**organization(), "acct": "acme@example.com"}).select("a.origin") == []


def test_an_organization_elsewhere_links_to_its_origin():
    link = one(page({**organization(), "acct": "acme@r.test", "url": "https://r.test/@acme"}), "a.origin")

    assert (link["href"], link.get_text()) == ("https://r.test/@acme", "view on r.test")


def test_the_page_renders_without_labels():
    shown = BeautifulSoup(template().render(account=organization(), statuses=[], handle="acme"), "html.parser")

    assert one(shown, "data.p-x-number-of-employees").get_text() == "11-50 employees"


def test_the_industry_shows_its_scheme_and_code():
    assert one(page(organization()), ".industry-code").get_text() == "(ISIC Rev. 5: 2593)"


def test_an_industry_without_a_scheme_shows_its_code():
    shown = page(organization(industry={"code": "2593", "scheme": None, "name": None}))

    assert texts(shown, ".p-x-industry .p-name, .industry-code") == ["2593", "(2593)"]

