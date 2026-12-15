# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest

from profed.components.client.templating import STANDARD_TEMPLATES, build_environment


@pytest.fixture(autouse=True)
def a_domain(monkeypatch):
    monkeypatch.setattr("profed.components.client.templating.domain", lambda: "example.com")


def _render():
    return build_environment(STANDARD_TEMPLATES, None).get_template("base.html").render()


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

