# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import random
import time

from profed import links
from profed.sanitize import as2_html_fields


HOSTILE = "<>/a\"= \nhtps:.&;"

LINK = "https://news.example/a"

OTHER = "https://news.example/b"

NOTE = "https://remote.example/notes/7"


def test_pieces_loses_nothing():
    samples = ["".join(random.choice(HOSTILE) for _ in range(40)) for _ in range(500)]

    assert all("".join(links.pieces(sample)) == sample for sample in samples)


def test_pieces_keeps_a_whole_anchor_together():
    assert links.pieces('a <a href="x">b</a> c') == ["a ", '<a href="x">b</a>', " c"]


def test_text_outside_anchors_skips_what_an_anchor_contains():
    assert links.text_outside_anchors('vor <a href="x">drin</a> nach') == ["vor ", " nach"]


def test_outside_anchors_replaces_only_the_text():
    assert links.outside_anchors('a <a href="x">a</a> a', lambda text: text.replace("a", "b")) == \
        'b <a href="x">a</a> b'


def test_linkified_wraps_a_bare_url():
    assert links.linkified("siehe https://example.org/x hier") == \
        'siehe <a href="https://example.org/x">https://example.org/x</a> hier'


def test_linkified_leaves_trailing_punctuation_outside_the_link():
    assert links.linkified("ende https://example.org/x.") == \
        'ende <a href="https://example.org/x">https://example.org/x</a>.'


def test_linkified_keeps_a_closing_parenthesis_that_belongs_to_the_url():
    assert links.linkified("siehe https://example.org/a_(b) hier") == \
        'siehe <a href="https://example.org/a_(b)">https://example.org/a_(b)</a> hier'


def test_linkified_drops_a_closing_parenthesis_that_does_not():
    assert links.linkified("(siehe https://example.org/x)") == \
        '(siehe <a href="https://example.org/x">https://example.org/x</a>)'


def test_linkified_leaves_an_existing_anchor_alone():
    markup = '<a href="https://example.org/x">https://example.org/x</a>'

    assert links.linkified(markup) == markup


def test_linkified_does_not_escape_an_entity_twice():
    assert links.linkified("https://example.org/?a=1&amp;b=2") == \
        '<a href="https://example.org/?a=1&amp;b=2">https://example.org/?a=1&amp;b=2</a>'


def test_linkified_ignores_text_without_a_scheme():
    assert links.linkified("example.org/x und mailto:a@b.test") == "example.org/x und mailto:a@b.test"


def test_linked_urls_finds_every_link_once_in_order():
    markup = '<a href="https://b.test/2">b</a> <a href="https://a.test/1">a</a> <a href="https://b.test/2">b</a>'

    assert links.linked_urls(markup) == ["https://b.test/2", "https://a.test/1"]


def test_linked_urls_skips_mentions_and_hashtags():
    markup = ('<a class="u-url mention" href="https://m.test/@a">@a</a> '
              '<a class="hashtag" href="https://m.test/tags/x">#x</a> '
              '<a href="https://x.test/y">y</a>')

    assert links.linked_urls(markup) == ["https://x.test/y"]


def test_linked_urls_skips_what_is_not_http():
    assert links.linked_urls('<a href="mailto:a@b.test">mail</a>') == []


def test_link_urls_reads_every_link_entry_in_order():
    obj = {"attachment": [{"type": "Link", "href": OTHER}, {"type": "Link", "href": LINK}]}

    assert links.link_urls(obj) == [OTHER, LINK]


def test_link_urls_reports_a_repeated_href_once():
    obj = {"attachment": [{"type": "Link", "href": LINK}, {"type": "Link", "href": LINK}]}

    assert links.link_urls(obj) == [LINK]


def test_link_urls_skips_what_is_not_a_link():
    obj = {"attachment": [{"type": "Document", "url": LINK, "href": LINK}, {"type": "Link", "href": OTHER}]}

    assert links.link_urls(obj) == [OTHER]


def test_link_urls_skips_a_link_without_a_usable_href():
    obj = {"attachment": [{"type": "Link"}, {"type": "Link", "href": None}, {"type": "Link", "href": 7}]}

    assert links.link_urls(obj) == []


def test_link_urls_skips_entries_that_are_not_objects():
    obj = {"attachment": [LINK, 7, None, {"type": "Link", "href": OTHER}]}

    assert links.link_urls(obj) == [OTHER]


def test_link_urls_reads_a_single_entry_that_is_not_in_a_list():
    assert links.link_urls({"attachment": {"type": "Link", "href": LINK}}) == [LINK]


def test_link_urls_of_an_object_without_attachments_is_empty():
    assert links.link_urls({"id": NOTE}) == []
    assert links.link_urls({"attachment": None}) == []


def test_link_urls_of_something_that_is_not_an_object_is_empty():
    assert links.link_urls(NOTE) == []
    assert links.link_urls(None) == []


def test_attachments_of_a_list_is_the_list():
    entries = [{"type": "Link", "href": "https://a.test/1"}]

    assert links.attachments({"attachment": entries}) == entries


def test_attachments_of_a_single_entry_is_a_list_with_it():
    entry = {"type": "Link", "href": "https://a.test/1"}

    assert links.attachments({"attachment": entry}) == [entry]


def test_attachments_without_an_attachment_is_empty():
    assert links.attachments({"attachment": None}) == []
    assert links.attachments({}) == []
    assert links.attachments("https://a.test/1") == []


def test_with_link_attachments_appends_to_a_single_entry_that_is_not_in_a_list():
    image = {"type": "Document", "url": "https://a.test/i.png"}
    out = links.with_link_attachments({"object": {"content": "see <a href=\"https://a.test/1\">x</a>",
                                                  "attachment": image}})

    assert out["object"]["attachment"] == [image, {"type": "Link", "href": "https://a.test/1"}]


def test_with_link_attachments_leaves_a_content_that_is_not_text_alone():
    activity = {"object": {"content": {"de": '<a href="https://a.test/1">x</a>'}}}

    assert links.with_link_attachments(activity) == activity


def test_linked_urls_of_something_that_is_not_markup_is_empty():
    assert links.linked_urls(None) == []
    assert links.linked_urls({"de": '<a href="https://a.test/1">x</a>'}) == []


def test_linkified_document_covers_content_and_summary():
    document = {"object": {"content": "a https://a.test/1", "summary": "b https://b.test/2", "name": "c"}}
    out = links.linkified_document(document, as2_html_fields)

    assert '<a href="https://a.test/1">' in out["object"]["content"]
    assert '<a href="https://b.test/2">' in out["object"]["summary"]
    assert out["object"]["name"] == "c"


def test_linkified_document_covers_a_language_map():
    document = {"object": {"contentMap": {"de": "a https://a.test/1"}}}

    out = links.linkified_document(document, as2_html_fields)

    assert '<a href="https://a.test/1">' in out["object"]["contentMap"]["de"]


def test_linkified_document_leaves_a_string_object_alone():
    assert links.linkified_document({"object": "https://a.test/1"}, as2_html_fields) == \
        {"object": "https://a.test/1"}


def test_many_links_beside_many_attachments_take_no_time():
    began = time.process_time()

    content = "".join(f"<a href='https://a.example/{n}'>" for n in range(8000))
    attachment = [{"type": "Link", "href": f"https://b.example/{n}"} for n in range(8000)]

    found = links.with_link_attachments({"object": {"content": content, "attachment": attachment}})

    assert len(found["object"]["attachment"]) == 16000
    assert time.process_time() - began < 5


def test_a_link_that_is_attached_already_is_not_added():
    note = {"content": "<a href=\"https://a.example/1\">x</a><a href=\"https://a.example/2\">y</a>",
            "attachment": {"type": "Link", "href": "https://a.example/1"}}

    attached = links.with_link_attachments({"object": note})["object"]["attachment"]

    assert [entry["href"] for entry in attached] == ["https://a.example/1", "https://a.example/2"]

