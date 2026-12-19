# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import re
from html.parser import HTMLParser
from pathlib import Path

import pytest
from profed.components.client.templating import build_environment, standard_templates

STYLE_CSS = Path(__file__).parents[3] / "src/profed/components/client/static/style.css"


def _status(status_id, content, acct="bob@remote.example"):
    return {"id": status_id,
            "uri": f"https://remote.example/notes/{status_id}",
            "url": f"https://remote.example/notes/{status_id}",
            "created_at": "2026-12-11T10:00:00+00:00",
            "content": content,
            "visibility": "public",
            "spoiler_text": "",
            "sensitive": False,
            "media_attachments": [],
            "mentions": [],
            "tags": [],
            "account": {"acct": acct, "username": acct.split("@")[0], "display_name": "", "avatar": None}}


def _boost(status_id, shared, acct="dora@remote.example"):
    return {**_status(status_id, "", acct=acct), "reblog": shared}


def _block(changes, more=0):
    return {"parts": [_status("1", "<p>the root post</p>", acct="alice")], "changes": changes, "more": more}


@pytest.fixture(autouse=True)
def a_domain(monkeypatch):
    monkeypatch.setattr("profed.components.client.templating.domain", lambda: "example.com")


def _rendered(changes, more=0):
    environment = build_environment(standard_templates(), None)
    return environment.from_string('{% from "block.html" import timeline_block %}'
                                   "{{ timeline_block(block) }}").render(block=_block(changes, more))


def _flat(body):
    return " ".join(body.split())


def _section(body):
    return _flat(body[body.index('<section class="changes">'):body.index("</section>")])


def _classes_around(body, wanted):
    class Ancestry(HTMLParser):
        def __init__(self):
            super().__init__()
            self.open: list = []
            self.found: list = []

        def handle_starttag(self, tag, attrs):
            classes = (dict(attrs).get("class") or "").split()
            if wanted in classes:
                self.found = [name for entry in self.open for name in entry[1]]
            if tag not in ("img", "br", "input", "meta", "link", "hr"):
                self.open.append((tag, classes))

        def handle_endtag(self, tag):
            while self.open and self.open.pop()[0] != tag:
                pass

    parser = Ancestry()
    parser.feed(body)
    return parser.found


def _rule(selector):
    return re.findall(r"^" + re.escape(selector) + r"\s*\{([^}]*)\}", STYLE_CSS.read_text(encoding="utf-8"),
                      re.MULTILINE)[0]


def test_a_discussion_without_changes_shows_no_section():
    body = _rendered([])

    assert "the root post" in body
    assert "changes" not in body


def test_the_changes_sit_inside_the_discussion_entry():
    body = _rendered([_status("4", "<p>a later reply</p>")])

    assert "entry" in _classes_around(body, "changes")


def test_folding_away_the_root_never_hides_the_changes():
    body = _rendered([_status("4", "<p>a later reply</p>")])

    assert "thread-body" not in _classes_around(body, "changes")
    assert "thread-body" in _classes_around(body, "part-content")


def test_the_changes_follow_the_main_post():
    body = _rendered([_status("4", "<p>a later reply</p>")])

    assert body.index("the root post") < body.index("a later reply")


def test_a_reply_reads_as_one_line_with_its_author_and_an_excerpt():
    section = _section(_rendered([_status("4", "<p>Da muss ich erst mal ausholen.</p><p>Also …</p>",
                                          acct="christof@x.example")]))

    assert ('<span class="change-who">christof</span> responded: '
            '<span class="change-text">Da muss ich erst mal ausholen. Also …</span>') in section


def test_a_long_reply_is_cut_short():
    section = _section(_rendered([_status("4", "<p>" + "word " * 80 + "lastword</p>")]))

    assert "…</span>" in section
    assert "lastword" not in section


def test_a_change_is_no_full_post_any_more():
    section = _section(_rendered([_status("4", "<p>a later reply</p>")]))

    assert 'class="actions"' not in section
    assert "avatar" not in section
    assert "<p>" not in section


def test_more_puts_the_change_in_the_center_of_the_discussion():
    section = _section(_rendered([_status("4", "<p>a later reply</p>")]))

    assert '<a class="change-more" href="https://example.com/statuses/4#status-4">more</a>' in section


def test_more_and_the_time_stay_together_when_the_line_wraps():
    body = _rendered([_status("4", "<p>a later reply</p>")])

    assert "change-tail" in _classes_around(body, "change-more")
    assert "change-tail" in _classes_around(body, "change-time")
    assert "change-tail" not in _classes_around(body, "change-text")


def test_a_boost_of_what_the_block_already_shows_names_only_the_booster():
    section = _section(_rendered([_boost("7", _status("1", "<p>the root post</p>", acct="alice"))]))

    assert '<span class="change-who">dora</span> shared <span class="change-tail">' in section
    assert "change-text" not in section


def test_a_boost_of_another_post_shows_what_was_shared_and_leads_to_it():
    section = _section(_rendered([_boost("7", _status("4", "<p>a shared reply</p>"))]))

    assert ('<span class="change-who">dora</span> shared: '
            '<span class="change-text">a shared reply</span>') in section
    assert 'href="https://example.com/statuses/4#status-4">more' in section


def test_a_change_behind_a_content_warning_shows_the_warning_and_not_the_text():
    body = _rendered([{**_status("5", "<p>the hidden words</p>"), "spoiler_text": "politics"}])

    assert '<span class="change-text change-warning">CW: politics</span>' in _section(body)
    assert "the hidden words" not in body


def test_a_change_without_text_has_no_colon():
    section = _section(_rendered([_status("4", "")]))

    assert '<span class="change-who">bob</span> responded <span class="change-tail">' in section


def test_the_changes_keep_their_order():
    section = _section(_rendered([_status("5", "<p>the newer one</p>"), _status("4", "<p>the older one</p>")]))

    assert section.index("the newer one") < section.index("the older one")
    assert section.count('<li class="change">') == 2


def test_further_changes_are_counted_and_lead_into_the_discussion():
    section = _section(_rendered([_status("4", "<p>a later reply</p>")], more=2))

    assert ('<p class="changes-more"><a href="https://example.com/statuses/1#status-1">'
            "2 more in this discussion</a></p>") in section


def test_every_part_of_the_entry_leads_to_its_own_center():
    body = _rendered([])

    assert '<div class="thread-part entry" data-href="https://example.com/statuses/1#status-1">' in body


def test_without_further_changes_nothing_is_counted():
    assert "changes-more" not in _rendered([_status("4", "<p>a later reply</p>")], more=0)


def test_every_second_discussion_lies_on_a_tinted_ground():
    rule = _rule(".posts > .thread:nth-of-type(even)")

    assert "--ground: var(--surface)" in rule
    assert "background: var(--ground)" in rule


def test_discussions_are_told_apart_by_their_ground_and_not_by_a_line():
    assert "border-top: 0" in _rule(".posts > .thread")


def test_a_folded_post_fades_into_the_ground_it_lies_on():
    css = STYLE_CSS.read_text(encoding="utf-8")

    assert "transparent, Canvas)" not in css
    assert css.count("linear-gradient(to bottom, transparent, var(--ground))") == 2
    assert "--ground:      Canvas;" in css


def test_the_changes_hang_under_the_text_and_not_under_the_avatar():
    width = re.findall(r"width:\s*(\d+px)", _rule(".author .avatar"))[0]
    gap = re.findall(r"gap:\s*([\d.]+rem)", _rule(".author"))[0]

    assert f"margin: .7rem 0 0 calc({width} + {gap})" in _rule(".changes")


def test_no_line_separates_the_changes_from_their_discussion():
    assert "border" not in _rule(".changes")


def test_more_and_the_time_never_break_apart():
    assert "white-space: nowrap" in _rule(".change-tail")

