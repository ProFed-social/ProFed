# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest
from bs4 import BeautifulSoup

from profed.components.client.templating import build_environment, standard_templates


@pytest.fixture(autouse=True)
def a_domain(monkeypatch):
    monkeypatch.setattr("profed.components.client.templating.domain", lambda: "example.com")


def _render():
    return build_environment(standard_templates(), None).get_template("base.html").render()


def test_the_page_carries_a_region_for_request_errors():
    assert "data-client-error" in _render()


def test_the_error_region_starts_out_hidden():
    assert "data-client-error hidden>" in _render()


def test_the_error_region_announces_itself_to_screen_readers():
    assert 'role="alert"' in _render()


def test_the_error_region_sits_outside_the_part_that_gets_swapped():
    assert "data-client-error" in _render().split("</main>")[1]


def test_the_error_region_can_be_dismissed():
    assert "data-client-error-close" in _render()


def test_the_scripts_for_cards_and_errors_are_loaded():
    html = _render()

    assert '<script src="/static/card_player.js" defer></script>' in html
    assert '<script src="/static/client_errors.js" defer></script>' in html


def test_the_script_that_opens_a_post_on_click_is_loaded():
    assert '<script src="/static/entry_link.js" defer></script>' in _render()


def test_the_script_that_keeps_the_tree_levels_in_a_cookie_is_loaded():
    assert '<script src="/static/tree_levels.js" defer></script>' in _render()


def menu(**context):
    def html() -> str:
        return build_environment(standard_templates(), None).get_template("base.html").render(**context)
    return [(link.get_text(), link["href"]) for link in BeautifulSoup(html(), "html.parser").select("#masthead-nav a")]


def test_a_member_finds_the_profile_editor_in_the_menu():
    assert ("Edit profile", "/profile/edit") in menu(current_username="alice", signed_in=True)


def test_a_pending_profile_only_offers_the_editor_and_logout():
    assert menu(signed_in=True, profile_pending=True, login_url="/login") == [("Create profile", "/profile/edit"),
                                                                              ("Logout", "/logout")]


def test_an_anonymous_visitor_only_gets_the_login():
    assert menu(login_url="/login?next=%2F") == [("Login", "/login?next=%2F")]


def test_the_script_of_the_profile_editor_is_loaded():
    assert '<script src="/static/profile_editor.js" defer></script>' in _render()


def one(node, selector: str):
    [found] = node.select(selector)
    return found


def page(**context) -> BeautifulSoup:
    return BeautifulSoup(build_environment(standard_templates(), None).get_template("base.html").render(**context),
                         "html.parser")


def alice(**context) -> dict:
    return {"current_username": "alice",
            "current_display_name": "Alice",
            "current_avatar": "https://example.com/media/alice.png",
            "signed_in": True,
            **context}


def amce(**context) -> dict:
    return alice(current_username="amce_", current_display_name="AMCE", current_avatar=None, acting="o1", **context)


def test_the_menu_leads_to_the_organizations():
    assert ("Organizations", "/organizations") in menu(**alice())


def test_acting_for_an_organization_edits_the_organization():
    assert [href for text, href in menu(**amce())] == ["/@amce_",
                                                       "/organizations/o1/edit",
                                                       "/organizations",
                                                       "/conversations",
                                                       "/bookmarks",
                                                       "/files",
                                                       "/settings",
                                                       "/logout"]


def test_the_active_identity_shows_its_avatar():
    [button] = page(**alice()).select(".identity-button")

    assert one(button, "img.avatar")["src"] == "https://example.com/media/alice.png"
    assert button["popovertarget"] == "identity-menu"
    assert "acting" not in button["class"]


def test_an_organization_without_a_picture_shows_its_initials():
    [button] = page(**amce()).select(".identity-button")

    assert one(button, ".avatar-fallback").get_text() == "AM"
    assert "acting" in button["class"]


def test_the_identity_menu_names_the_active_identity():
    current = one(page(**amce()), "#identity-menu .identity-current")

    shown = (one(current, ".identity-name").get_text(), one(current, ".acct").get_text())

    assert shown == ("AMCE", "@amce_")


def test_the_identity_menu_loads_the_others_when_it_opens():
    others = one(page(**alice()), "#identity-menu .identity-others")

    assert (others["hx-get"], others["hx-trigger"]) == ("/identities", "toggle from:#identity-menu once")


def test_nobody_signed_in_has_no_identity_menu():
    assert page(login_url="/login").select(".identity-button, #identity-menu") == []


def test_a_pending_profile_has_no_identity_menu():
    assert page(signed_in=True, profile_pending=True, login_url="/login").select("#identity-menu") == []


def test_an_older_session_shows_the_username():
    assert one(page(current_username="christof", signed_in=True), ".identity-name").get_text() == "christof"


def test_acting_for_an_organization_says_so_when_posting():
    hint = one(page(**amce()), ".compose-acting")
    words = one(hint, "span:not(.avatar)").get_text()

    assert (one(hint, ".avatar-fallback").get_text(), words) == ("AM", "Posting as AMCE")


def test_the_hint_asks_whether_the_organization_names_the_member_when_the_editor_opens():
    hint = one(page(**amce()), ".compose-acting")

    assert (hint["hx-get"], hint["hx-trigger"], hint["hx-swap"]) == ("/compose/acting",
                                                                     "compose:opened from:closest form",
                                                                     "innerHTML")


def test_a_person_posts_without_a_hint():
    assert page(**alice()).select(".compose-acting") == []

