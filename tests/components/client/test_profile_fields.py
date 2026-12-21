# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import mf2py
import pytest
from bs4 import BeautifulSoup, Tag

from profed.components.client.templating import build_environment, standard_templates


@pytest.fixture(autouse=True)
def a_domain(monkeypatch):
    monkeypatch.setattr("profed.components.client.templating.domain", lambda: "example.com")


def one(node, selector: str):
    [found] = node.select(selector)
    return found


def field(name: str, value: str, **changes) -> dict:
    return {"name": name, "value": value, "verified_at": None, **changes}


def account(*fields: dict, **changes) -> dict:
    return {"id": "1",
            "username": "alice",
            "acct": "alice",
            "display_name": "Alice",
            "url": "https://example.com/@alice",
            "avatar": "",
            "header": "",
            "note": "",
            "created_at": "2026-01-15T10:00:00+00:00",
            "statuses_count": 0,
            "following_count": 0,
            "followers_count": 0,
            "fields": list(fields),
            **changes}


def template():
    return build_environment(standard_templates(), None).get_template("profile.html")


def rendered(shown: dict) -> str:
    return template().render(account=shown, statuses=[], handle="alice")


def page(*fields: dict, **changes) -> BeautifulSoup:
    return BeautifulSoup(rendered(account(*fields, **changes)), "html.parser")


def card(*fields: dict, **changes) -> dict:
    parsed = mf2py.parse(doc=rendered(account(*fields, **changes)))
    assert isinstance(parsed, dict)
    [found] = [item for item in parsed["items"] if "h-card" in item["type"]]
    return found["properties"]


def entry(*fields: dict) -> Tag:
    return one(page(*fields), ".fields dd")


def test_a_web_address_is_a_url_of_the_card():
    assert card(field("Website", "https://alice.example"))["url"] == ["https://example.com/@alice",
                                                                      "https://alice.example"]


def test_a_web_address_stays_a_rel_me_link():
    assert one(entry(field("Website", "https://alice.example")), "a")["rel"] == ["me"]


def test_a_verified_web_address_keeps_its_mark():
    assert page(field("Website", "https://alice.example", verified_at="2026-01-16")).select(".field.verified dd a")


def test_a_phone_number_is_the_telephone_of_the_card():
    assert card(field("Phone", "+41 44 123 45 67"))["tel"] == ["+41 44 123 45 67"]


def test_a_phone_number_is_dialled():
    assert one(entry(field("Phone", "+41 44 123 45 67")), "a.p-tel")["href"] == "tel:+41441234567"


def test_a_fax_number_is_neither_telephone_nor_link():
    shown = entry(field("Fax", "+41 44 123 45 68"))

    assert (shown.select("a, .p-tel"), shown.get_text()) == ([], "+41 44 123 45 68")


def test_an_address_is_the_email_of_the_card():
    assert card(field("Contact", "alice@acme.example"))["email"] == ["mailto:alice@acme.example"]


def test_an_xmpp_address_is_instant_messaging_of_the_card():
    assert card(field("XMPP", "alice@acme.example"))["impp"] == ["xmpp:alice@acme.example"]


def test_a_fediverse_handle_is_an_own_property():
    assert card(field("Elsewhere", "@alice@social.example"))["x-fediverse"] == ["acct:alice@social.example"]


def test_a_fediverse_handle_links_to_its_page_here():
    shown = one(entry(field("Elsewhere", "@alice@social.example")), "a")

    assert (shown["href"], shown.get_text()) == ("/@alice@social.example", "@alice@social.example")


@pytest.mark.parametrize("name, value, property_name", [("Diaspora", "alice@pod.example", "x-diaspora"),
                                                        ("Nostr", "alice@acme.example", "x-nostr"),
                                                        ("Bitcoin", "₿alice@acme.example", "x-bitcoin"),
                                                        ("PayPal", "alice@acme.example", "x-paypal")])
def test_an_unlinked_address_is_an_own_property(name, value, property_name):
    assert (card(field(name, value))[property_name], entry(field(name, value)).select("a")) == ([value], [])


def test_a_lightning_address_is_linked():
    assert card(field("Lightning", "alice@acme.example"))["x-lightning"] == ["lightning:alice@acme.example"]


def test_a_matrix_handle_opens_the_app():
    assert one(entry(field("Matrix", "@alice:acme.example")), "a.u-impp")["href"] == "matrix:u/alice:acme.example"


def test_a_matrix_handle_offers_matrix_to_later():
    fallback = one(entry(field("Matrix", "@alice:acme.example")), "a.matrix-fallback")

    assert ((fallback["href"], fallback.get_text(), fallback.has_attr("hidden")) ==
            ("https://matrix.to/#/@alice:acme.example", "Open via matrix.to", True))


def test_the_matrix_fallback_is_no_property():
    assert card(field("Matrix", "@alice:acme.example"))["impp"] == ["matrix:u/alice:acme.example"]


def test_only_matrix_offers_a_fallback():
    assert entry(field("XMPP", "alice@acme.example")).select(".matrix-fallback") == []


def test_the_profile_page_loads_the_matrix_script():
    assert page().select("script[src='/static/matrix_link.js']")


def test_remote_markup_without_an_address_keeps_its_link():
    shown = one(entry(field("Blog", '<a href="https://blog.example" rel="me">My blog</a>')), "a")

    assert (shown["href"], shown.get_text()) == ("https://blog.example", "My blog")


def test_remote_markup_with_an_address_is_classified():
    shown = entry(field("Mail", '<a href="mailto:alice@acme.example">alice@acme.example</a>'))

    assert one(shown, "a.u-email")["href"] == "mailto:alice@acme.example"


def test_markup_in_a_web_address_is_escaped():
    assert "<script>" not in str(entry(field("Website", 'https://a.test/"><script>x</script>')))


def test_markup_in_plain_text_is_sanitised():
    assert "<script>" not in str(entry(field("Note", "<script>alert(1)</script>")))


def test_plain_text_stays_plain():
    assert entry(field("Location", "Zürich")).decode_contents() == "Zürich"


def test_an_organization_classifies_its_fields_too():
    organization = account(field("Phone", "+41 44 123 45 67"),
                           organization={"specialities": [], "languages": [], "locations": [], "children": []})

    assert one(BeautifulSoup(rendered(organization), "html.parser"), ".organization-profile .fields a.p-tel")


def drawn(shown: Tag) -> str:
    return str(one(shown, ".field-logo")["style"])


def test_a_known_host_shows_its_logo():
    assert drawn(entry(field("Code", "https://github.com/alice"))) == "--logo: url(/static/logos/github.svg)"


def test_the_software_behind_a_host_shows_its_logo():
    assert "/forgejo.svg" in drawn(entry(field("Code", "https://git.acme.example/alice", software="forgejo")))


def test_a_handle_on_unknown_software_shows_the_fediverse():
    assert "/fediverse.svg" in drawn(entry(field("Elsewhere", "@alice@social.example")))


def test_a_phone_number_shows_a_phone():
    assert "/phone.svg" in drawn(entry(field("Phone", "+41 44 123 45 67")))


def test_the_logo_is_hidden_from_screen_readers():
    assert one(entry(field("Code", "https://github.com/alice")), ".field-logo")["aria-hidden"] == "true"


def test_the_logo_stands_before_the_link():
    assert [child.name for child in entry(field("Code", "https://github.com/alice")).find_all(recursive=False)] == [
        "span", "a"]


def test_the_logo_adds_no_property():
    assert card(field("Phone", "+41 44 123 45 67"))["tel"] == ["+41 44 123 45 67"]


def test_plain_text_shows_no_logo():
    assert entry(field("Location", "Zürich")).select(".field-logo") == []

