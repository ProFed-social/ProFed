# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest
from bs4 import BeautifulSoup

from profed.components.client.templating import build_environment, is_picture, standard_templates
from profed.models.mastodon import placeholder_avatar, placeholder_header

from _fakes import configured


@pytest.fixture(autouse=True)
def instance():
    with configured({"profed": {"run": ""}, "web_server": {"domain": "profed.example"}}):
        yield


def card(avatar: str, header: str) -> BeautifulSoup:
    account = {"acct": "alice@profed.example",
               "username": "alice",
               "display_name": "Alice Example",
               "url": "https://profed.example/@alice",
               "avatar": avatar,
               "header": header,
               "created_at": "2026-01-01T00:00:00+00:00",
               "fields": []}
    rendered = build_environment(standard_templates(), None).get_template("profile_card.html").render(account=account)
    return BeautifulSoup(rendered, "html.parser")


@pytest.mark.parametrize("url, expected", [("https://profed.example/media/a", True),
                                           ("https://profed.example/static/avatar.png", False),
                                           ("https://profed.example/static/header.png", False),
                                           ("https://elsewhere.example/static/avatar.png", True),
                                           ("", False),
                                           (None, False)])
def test_only_own_pictures_count(url, expected):
    assert is_picture(url) is expected


def test_a_placeholder_avatar_leaves_the_initials():
    shown = card(placeholder_avatar(), placeholder_header())

    assert shown.select("img.avatar") == []
    assert shown.select(".avatar-fallback")[0].get_text(strip=True) == "AL"
    assert shown.select("img.header") == []


def test_own_pictures_are_shown():
    shown = card("https://profed.example/media/a", "https://profed.example/media/h")

    assert shown.select("img.avatar")[0]["src"] == "https://profed.example/media/a"
    assert shown.select("img.header")[0]["src"] == "https://profed.example/media/h"

