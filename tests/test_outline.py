# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import time

import pytest

from profed.outline import longest_outline, longest_page, outline, page_tags, parsed


def test_the_outline_keeps_what_describes_a_page():
    page = ("<!doctype html><html><head><title>T</title><meta property=\"og:title\" content=\"A &amp; B\">"
            "<link rel=\"alternate\" type=\"application/json+oembed\" href=\"/o\"><base href=\"/x/\"></head>"
            "<body><script>a</script><div><a rel=\"me\" class=\"mention\" href=\"/me\">x</a></div></body></html>")

    soup = parsed(page, page_tags())

    assert soup.title is not None and soup.title.get_text() == "T"
    assert [tag.attrs for tag in soup.find_all(["meta", "link", "base", "a"])] == [
        {"property": "og:title", "content": "A & B"},
        {"rel": ["alternate"], "type": "application/json+oembed", "href": "/o"},
        {"href": "/x/"},
        {"rel": ["me"], "class": ["mention"], "href": "/me"}]
    assert soup.find(["div", "script"]) is None


def test_only_the_tags_asked_for_are_kept():
    assert outline("<iframe src=\"https://a.example/\"></iframe><a href=\"/x\">y</a>", {"iframe"}) == (
        "<iframe src=\"https://a.example/\"></iframe>y")


@pytest.mark.parametrize("piece", ["<a ", "<a>", "<", "<b>", "<!--", "<meta name=\"a\">", "<a href=\"/x\">", "&amp;"])
def test_no_page_takes_long(piece):
    began = time.process_time()

    parsed(piece * (4_000_000 // len(piece)), page_tags())

    assert time.process_time() - began < 10


def test_the_outline_has_a_limited_length():
    assert len(outline("<" * 2_000_000, set())) == longest_outline()


def test_only_the_beginning_of_a_page_is_read():
    def titled(before):
        return parsed("x" * before + "<title>T</title>", {"title"}).title

    assert titled(100) is not None
    assert "T" not in outline("<p>" * longest_page() + "T", set())

