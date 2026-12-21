# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest

from profed.contacts import Contact, classified, host_of
from profed.logos import keys, logo_of, wanted_host


def logo(name: str, value: str, software=None):
    return logo_of(classified(name, value), name, software)


def test_a_web_address_names_its_host():
    assert host_of(classified("Code", "https://Git.Example.org/alice")) == "git.example.org"


def test_a_fediverse_handle_names_its_host():
    assert host_of(classified("Elsewhere", "@alice@Social.Example")) == "social.example"


def test_an_email_address_names_no_host():
    assert host_of(classified("Mail", "alice@acme.example")) is None


@pytest.mark.parametrize("value, key", [("https://github.com/alice", "github"),
                                        ("https://gist.github.com/alice", "github"),
                                        ("https://www.linkedin.com/in/alice", "linkedin"),
                                        ("https://codeberg.org/alice", "codeberg"),
                                        ("https://bsky.app/profile/alice", "bluesky"),
                                        ("https://youtu.be/xyz", "youtube"),
                                        ("https://alice.bandcamp.com", "bandcamp"),
                                        ("https://open.spotify.com/artist/1", "spotify"),
                                        ("https://twitter.com/alice", "x"),
                                        ("https://liberapay.com/alice", "liberapay")])
def test_a_known_host_has_its_logo(value, key):
    assert logo("Link", value) == key


def test_a_host_only_counts_as_a_whole_label():
    assert logo("Link", "https://notgithub.com/alice") == "link"


def test_the_software_of_a_host_decides_next():
    assert logo("Code", "https://git.acme.example/alice", "forgejo") == "forgejo"


def test_a_known_host_wins_over_the_software():
    assert logo("Code", "https://github.com/alice", "forgejo") == "github"


def test_unknown_software_falls_back_to_the_field_name():
    assert logo("GitLab (work)", "https://git.acme.example/alice", "unheard") == "gitlab"


def test_the_software_wins_over_the_field_name():
    assert logo("Gitea", "https://git.acme.example/alice", "forgejo") == "forgejo"


def test_the_software_name_is_read_in_any_case():
    assert logo("Code", "https://git.acme.example/alice", "Forgejo") == "forgejo"


def test_a_field_name_counts_only_as_a_whole_word():
    assert logo("Gitlabber", "https://git.acme.example/alice") == "link"


def test_a_delta_chat_invitation_shows_delta_chat():
    assert logo("Delta Chat", "https://i.delta.chat/#abc") == "deltachat"


def test_software_and_names_only_count_for_addresses_on_a_server():
    assert (logo("Mail", "alice@acme.example", "mastodon"), logo("Mastodon", "+41 44 123 45 67")) == ("mail", "phone")


def test_a_fediverse_handle_asks_even_on_a_known_web_host():
    assert wanted_host(classified("Elsewhere", "@alice@threads.net")) == "threads.net"


def test_a_web_address_without_hints_is_a_link():
    assert logo("Blog", "https://blog.acme.example") == "link"


def test_a_fediverse_handle_shows_its_software():
    assert logo("Elsewhere", "@alice@social.example", "mastodon") == "mastodon"


def test_a_fediverse_handle_on_unknown_software_uses_the_field_name():
    assert logo("Misskey", "alice@social.example") == "misskey"


def test_a_fediverse_handle_without_hints_is_the_fediverse():
    assert logo("Elsewhere", "@alice@social.example") == "fediverse"


def test_a_profed_handle_shows_profed():
    assert logo("Elsewhere", "@alice@profed.example", "profed") == "profed"


@pytest.mark.parametrize("software", ["gotosocial", "funkwhale"])
def test_more_fediverse_software_shows_its_logo(software):
    assert logo("Elsewhere", "@alice@social.example", software) == software


@pytest.mark.parametrize("name, key", [("GoToSocial", "gotosocial"), ("Funkwhale", "funkwhale")])
def test_more_fediverse_software_is_known_by_its_name(name, key):
    assert logo(name, "@alice@social.example") == key


def test_a_keyoxide_profile_shows_keyoxide():
    assert logo("Identity", "https://keyoxide.org/aspe:keyoxide.org:ABCDEF") == "keyoxide"


def test_a_keyoxide_instance_is_known_by_its_name():
    assert logo("Keyoxide", "https://keys.acme.example/aspe:keyoxide.org:ABCDEF") == "keyoxide"


@pytest.mark.parametrize("software, key", [("emissary", "emissary"),
                                           ("iceshrimp", "iceshrimp"),
                                           ("Iceshrimp.NET", "iceshrimp")])
def test_software_shares_a_logo_under_other_names(software, key):
    assert logo("Elsewhere", "@alice@social.example", software) == key


@pytest.mark.parametrize("name, key", [("Bandwagon", "emissary"),
                                       ("Emissary", "emissary"),
                                       ("Iceshrimp", "iceshrimp"),
                                       ("Iceshrimp.NET", "iceshrimp")])
def test_field_names_share_a_logo(name, key):
    assert logo(name, "https://music.acme.example/@alice") == key


def test_a_bandwagon_page_shows_emissary():
    assert logo("Music", "https://bandwagon.fm/@alice") == "emissary"


def test_another_name_is_no_logo_of_its_own():
    assert "iceshrimp.net" not in keys()


@pytest.mark.parametrize("name, value, key", [("Mail", "alice@acme.example", "mail"),
                                              ("Phone", "+41 44 123 45 67", "phone"),
                                              ("Fax", "+41 44 123 45 68", "fax"),
                                              ("Signal", "+41 79 123 45 67", "signal"),
                                              ("WhatsApp", "+41 79 123 45 67", "whatsapp"),
                                              ("XMPP", "alice@jabber.example", "xmpp"),
                                              ("Matrix", "@alice:matrix.example", "matrix"),
                                              ("iMessage", "alice@acme.example", "imessage"),
                                              ("Delta Chat", "alice@acme.example", "deltachat"),
                                              ("Teams", "alice@acme.example", "chat"),
                                              ("SIP", "alice@acme.example", "phone"),
                                              ("Diaspora", "alice@pod.example", "diaspora"),
                                              ("Nostr", "alice@acme.example", "nostr"),
                                              ("Lightning", "alice@acme.example", "lightning"),
                                              ("Bitcoin", "alice@acme.example", "bitcoin"),
                                              ("PayPal", "alice@acme.example", "paypal"),
                                              ("PayPal", "aliceacme", "paypal")])
def test_a_contact_has_its_logo(name, value, key):
    assert logo(name, value) == key


def test_plain_text_has_no_logo():
    assert logo("Location", "Zürich") is None


def test_a_web_address_asks_for_its_host():
    assert wanted_host(classified("Code", "https://git.acme.example/alice")) == "git.acme.example"


def test_a_known_host_needs_no_question():
    assert wanted_host(classified("Code", "https://github.com/alice")) is None


def test_a_fediverse_handle_asks_for_its_host():
    assert wanted_host(classified("Elsewhere", "@alice@social.example")) == "social.example"


@pytest.mark.parametrize("name, value", [("Mail", "alice@acme.example"),
                                         ("Matrix", "@alice:matrix.example"),
                                         ("Location", "Zürich"),
                                         ("PayPal", "aliceacme")])
def test_other_contacts_ask_for_nothing(name, value):
    assert wanted_host(classified(name, value)) is None


def test_every_logo_has_a_key():
    found = {logo(name, value, software)
             for name, value, software in [("Link", "https://github.com/a", None),
                                           ("Code", "https://g.example/a", "forgejo"),
                                           ("Mail", "a@b.example", None),
                                           ("Elsewhere", "@a@b.example", None)]}

    assert found <= set(keys())


def test_a_contact_without_a_logo_class_is_unknown():
    assert logo_of(Contact("text", "x"), "Note", None) is None

