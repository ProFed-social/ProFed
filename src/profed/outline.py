# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import nh3
from bs4 import BeautifulSoup


def longest_page() -> int:
    return 1_000_000


def longest_outline() -> int:
    return 500_000


def outline(html: str, tags: set[str]) -> str:
    return nh3.clean(html[:longest_page()],
                     tags=tags,
                     attributes={"*": {"class", "content", "href", "name", "property", "rel", "src", "type"}},
                     link_rel=None)[:longest_outline()]


def parsed(html: str, tags: set[str]) -> BeautifulSoup:
    return BeautifulSoup(outline(html, tags), "html.parser")


def page_tags() -> set[str]:
    return {"a", "base", "link", "meta", "title"}

