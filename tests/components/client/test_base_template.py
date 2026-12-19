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

