# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest

from profed.contacts import Contact, classified


def test_a_web_address_is_a_url():
    assert classified("Website", "https://acme.example/about") == Contact("url",
                                                                          "https://acme.example/about",
                                                                          href="https://acme.example/about")


def test_a_plain_http_address_is_a_url_too():
    assert classified("Blog", "http://acme.example").kind == "url"


def test_a_web_address_with_spaces_is_text():
    assert classified("Website", "https://acme example").kind == "text"


def test_a_mailto_address_shows_only_the_address():
    assert classified("Contact", "mailto:info@acme.example") == Contact("email",
                                                                        "info@acme.example",
                                                                        href="mailto:info@acme.example")


def test_a_mailto_address_shows_no_query():
    assert classified("Contact", "mailto:info@acme.example?subject=Hello").text == "info@acme.example"


def test_a_tel_address_shows_only_the_number():
    assert classified("Phone", "tel:+41441234567") == Contact("tel", "+41441234567", href="tel:+41441234567")


def test_an_xmpp_address_is_instant_messaging():
    assert classified("Chat", "xmpp:alice@acme.example") == Contact("impp",
                                                                    "alice@acme.example",
                                                                    href="xmpp:alice@acme.example",
                                                                    service="xmpp")


def test_a_sip_address_is_instant_messaging():
    assert classified("Call", "sip:alice@acme.example")[:2] == ("impp", "alice@acme.example")


def alice_on_matrix() -> Contact:
    return Contact("impp",
                   "@alice:acme.example",
                   href="matrix:u/alice:acme.example",
                   service="matrix",
                   fallback="https://matrix.to/#/@alice:acme.example")


def test_a_matrix_user_address_falls_back_to_matrix_to():
    assert classified("Chat", "matrix:u/alice:acme.example") == alice_on_matrix()


def test_a_matrix_room_address_falls_back_to_matrix_to():
    assert classified("Room", "matrix:r/tools:acme.example").fallback == "https://matrix.to/#/#tools:acme.example"


def test_a_lightning_address_is_linked():
    assert classified("Tips", "lightning:alice@acme.example") == Contact("lightning",
                                                                         "alice@acme.example",
                                                                         href="lightning:alice@acme.example")


def test_a_bitcoin_uri_is_linked():
    assert classified("Donate", "bitcoin:bc1qexample")[:3] == ("bitcoin", "bc1qexample", "bitcoin:bc1qexample")


def test_an_unknown_scheme_is_text():
    assert classified("Note", "javascript:alert(1)").kind == "text"


def test_a_scheme_is_read_in_any_case():
    assert classified("Mail", "MAILTO:info@acme.example").href == "mailto:info@acme.example"


def test_a_fediverse_handle_links_to_its_page_here():
    assert classified("Elsewhere", "@alice@social.example") == Contact("fediverse",
                                                                       "@alice@social.example",
                                                                       href="/@alice@social.example",
                                                                       value="acct:alice@social.example")


def test_a_lemmy_group_links_to_its_page_here():
    assert classified("Community", "!tools@lemmy.example") == Contact("fediverse",
                                                                      "!tools@lemmy.example",
                                                                      href="/@tools@lemmy.example",
                                                                      value="acct:tools@lemmy.example",
                                                                      service="group")


def test_a_bitcoin_handle_is_shown():
    assert classified("Donate", "₿alice@acme.example") == Contact("bitcoin", "₿alice@acme.example")


def test_a_matrix_handle_falls_back_to_matrix_to():
    assert classified("Chat", "@alice:acme.example") == alice_on_matrix()


def test_a_phone_number_is_dialled_with_digits_only():
    assert classified("Phone", "+41 44 123 45 67") == Contact("tel", "+41 44 123 45 67", href="tel:+41441234567")


def test_a_trunk_zero_after_the_country_code_is_dropped():
    assert classified("Phone", "+41 (0)44 123-45-67").href == "tel:+41441234567"


def test_a_national_number_keeps_its_zero():
    assert classified("Phone", "(044) 123 45 67").href == "tel:0441234567"


@pytest.mark.parametrize("value", ["123 45", "+41 44 123 45 6x", "12.12.2025", "2025-12-12", "+", "1234567-"])
def test_what_is_no_phone_number_is_text(value):
    assert classified("Phone", value).kind == "text"


def test_a_fax_number_is_not_a_phone():
    assert classified("Fax", "+41 44 123 45 68") == Contact("fax", "+41 44 123 45 68")


def test_a_signal_number_links_to_signal():
    assert classified("Signal", "+41 79 123 45 67") == Contact("tel",
                                                               "+41 79 123 45 67",
                                                               href="https://signal.me/#p/+41791234567",
                                                               service="signal")


def test_a_whatsapp_number_links_to_whatsapp():
    assert classified("WhatsApp", "+41 79 123 45 67") == Contact("tel",
                                                                 "+41 79 123 45 67",
                                                                 href="https://wa.me/41791234567",
                                                                 service="whatsapp")


def test_a_messenger_number_without_country_code_is_called():
    assert classified("Signal", "079 123 45 67").href == "tel:0791234567"


def test_an_address_is_an_email_by_default():
    assert classified("Contact", "info@acme.example") == Contact("email",
                                                                 "info@acme.example",
                                                                 href="mailto:info@acme.example")


@pytest.mark.parametrize("name", ["XMPP", "Jabber", "My Snikket", "Conversations", "Quicksy"])
def test_an_address_under_an_xmpp_name_is_xmpp(name):
    assert classified(name, "alice@acme.example").href == "xmpp:alice@acme.example"


def test_an_address_under_sip_is_sip():
    assert classified("SIP", "alice@acme.example").href == "sip:alice@acme.example"


def test_an_address_under_teams_opens_a_chat():
    assert classified("Microsoft Teams", "alice+work@acme.example") == Contact(
        "impp",
        "alice+work@acme.example",
        href="https://teams.microsoft.com/l/chat/0/0?users=alice%2Bwork%40acme.example",
        service="teams")


def test_an_address_under_imessage_opens_imessage():
    assert classified("iMessage", "alice@acme.example").href == "imessage:alice@acme.example"


@pytest.mark.parametrize("name", ["Delta Chat", "DeltaChat", "delta-chat"])
def test_an_address_under_delta_chat_is_an_email(name):
    assert classified(name, "alice@acme.example") == Contact("email",
                                                             "alice@acme.example",
                                                             href="mailto:alice@acme.example",
                                                             service="deltachat")


@pytest.mark.parametrize("name", ["Mastodon", "Fediverse", "Misskey (work)", "pixelfed", "ProFed"])
def test_an_address_under_a_fediverse_name_is_a_handle(name):
    assert classified(name, "alice@social.example") == Contact("fediverse",
                                                               "alice@social.example",
                                                               href="/@alice@social.example",
                                                               value="acct:alice@social.example")


def test_an_address_under_diaspora_is_shown():
    assert classified("Diaspora*", "alice@pod.example") == Contact("diaspora", "alice@pod.example")


def test_an_address_under_nostr_is_shown():
    assert classified("Nostr", "alice@acme.example") == Contact("nostr", "alice@acme.example")


def test_an_address_under_lightning_is_linked():
    assert classified("Lightning", "alice@acme.example").href == "lightning:alice@acme.example"


def test_an_address_under_bitcoin_is_shown():
    assert classified("Bitcoin", "alice@acme.example") == Contact("bitcoin", "alice@acme.example")


def test_paypal_is_no_email():
    assert classified("PayPal", "alice@acme.example") == Contact("paypal", "alice@acme.example")


def test_a_paypal_me_name_is_linked():
    assert classified("PayPal", "aliceacme") == Contact("url",
                                                        "aliceacme",
                                                        href="https://paypal.me/aliceacme",
                                                        service="paypal")


def test_a_bare_name_elsewhere_is_text():
    assert classified("Nickname", "aliceacme") == Contact("text", "aliceacme")


def test_a_paypal_me_address_is_linked():
    assert classified("PayPal", "paypal.me/aliceacme").href == "https://paypal.me/aliceacme"


def test_names_match_whole_words_only():
    assert classified("Sipping tea", "alice@acme.example").kind == "email"


def test_markup_is_read_as_its_text():
    assert classified("Code", '<a href="https://git.example/a" rel="me"><span class="invisible">https://</span>'
                              '<span>git.example/a</span></a>').href == "https://git.example/a"


def test_markup_without_an_address_is_text():
    assert classified("Blog", '<a href="https://blog.example">My blog</a>') == Contact("text", "My blog")


def test_plain_text_stays_text():
    assert classified("Location", "Zürich") == Contact("text", "Zürich")


@pytest.mark.parametrize("kind, property_name", [("url", "u-url"),
                                                 ("email", "u-email"),
                                                 ("tel", "p-tel"),
                                                 ("impp", "u-impp"),
                                                 ("fediverse", "u-x-fediverse"),
                                                 ("diaspora", "p-x-diaspora"),
                                                 ("nostr", "p-x-nostr"),
                                                 ("lightning", "u-x-lightning"),
                                                 ("bitcoin", "p-x-bitcoin"),
                                                 ("paypal", "p-x-paypal"),
                                                 ("fax", None),
                                                 ("text", None)])
def test_every_kind_has_its_microformat(kind, property_name):
    assert Contact(kind, "x").mf2 == property_name

