# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest

from profed.markup import html_of, markdown_of


def test_markdown_becomes_paragraphs_emphasis_and_links():
    assert html_of("Senior **Engineer** at [Example](https://example.org)\n\nSecond paragraph") == (
        '<p>Senior <strong>Engineer</strong> at '
        '<a href="https://example.org" rel="nofollow noopener noreferrer">Example</a></p>\n'
        '<p>Second paragraph</p>')


def test_a_markdown_list_becomes_an_html_list():
    assert html_of("- one\n- two") == "<ul>\n<li>one</li>\n<li>two</li>\n</ul>"


def test_html_inside_markdown_passes_the_sanitizer():
    assert html_of('Uses <abbr title="Common Gateway Interface">CGI</abbr><script>alert(1)</script>') == (
        '<p>Uses <abbr title="Common Gateway Interface">CGI</abbr></p>')


def test_empty_markdown_is_empty_html():
    assert html_of("") == ""


def test_html_becomes_markdown():
    assert markdown_of('<p>Senior <strong>Engineer</strong> at <a href="https://example.org">Example</a></p>'
                       '<ul><li>one</li><li>two</li></ul>') == (
        "Senior **Engineer** at [Example](https://example.org)\n\n- one\n- two")


@pytest.mark.parametrize("element", ['<abbr title="Common Gateway Interface">CGI</abbr>',
                                     '<span class="h-card">Alice</span>',
                                     "<u>underlined</u>",
                                     "<sub>2</sub>",
                                     "<sup>2</sup>",
                                     "<small>fine print</small>",
                                     "<del>gone</del>",
                                     '<a class="mention" href="https://example.org/@alice">@alice</a>'])
def test_what_markdown_cannot_say_stays_html(element):
    assert markdown_of(f"<p>Before {element} after</p>") == f"Before {element} after"


def test_a_link_keeps_its_title_and_the_spaces_around_it():
    assert markdown_of('<p>See<a href="https://example.org" title="The site"> Example </a>now</p>') == (
        'See [Example](https://example.org "The site") now')


def test_quotes_in_a_link_title_survive_the_way_back():
    html = ('<p><a href="https://example.org" title="The &quot;best&quot; site" rel="nofollow noopener noreferrer">'
            'Example</a></p>')

    assert html_of(markdown_of(html)) == html


def test_a_link_with_parentheses_survives_the_way_back():
    html = ('<p><a href="https://en.wikipedia.org/wiki/Mercury_(planet)" rel="nofollow noopener noreferrer">'
            'Mercury</a></p>')

    assert html_of(markdown_of(html)) == html


def test_an_unbalanced_parenthesis_in_a_link_target_survives_the_way_back():
    html = '<p><a href="https://example.org/smile:)" rel="nofollow noopener noreferrer">Smile</a></p>'

    assert html_of(markdown_of(html)) == html


def test_a_link_without_target_is_its_text():
    assert markdown_of("<p>Just <a>text</a></p>") == "Just text"


def test_empty_html_is_empty_markdown():
    assert markdown_of("") == ""


def test_kept_html_survives_the_way_back():
    html = '<p>Uses <abbr title="Common Gateway Interface">CGI</abbr> and <strong>Perl</strong></p>'

    assert html_of(markdown_of(html)) == html

