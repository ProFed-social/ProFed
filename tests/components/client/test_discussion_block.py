# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest
from profed.components.client.templating import STANDARD_TEMPLATES, build_environment


def _status(id, content, acct="bob@remote.example"):
    return {"id": id,
            "uri": f"https://remote.example/notes/{id}",
            "url": f"https://remote.example/notes/{id}",
            "created_at": "2026-12-11T10:00:00+00:00",
            "content": content,
            "visibility": "public",
            "spoiler_text": "",
            "sensitive": False,
            "media_attachments": [],
            "mentions": [],
            "tags": [],
            "account": {"acct": acct, "username": acct.split("@")[0], "display_name": "", "avatar": None}}


def _boost(id, shared, acct="dora@remote.example"):
    return {**_status(id, "", acct=acct), "reblog": shared}


def _block(changes):
    return {"parts": [_status("1", "<p>the root post</p>", acct="alice")], "changes": changes}


@pytest.fixture(autouse=True)
def a_domain(monkeypatch):
    monkeypatch.setattr("profed.components.client.templating.domain", lambda: "example.com")


def _rendered(changes):
    environment = build_environment(STANDARD_TEMPLATES, None)
    return environment.from_string('{% from "block.html" import timeline_block %}'
                                   "{{ timeline_block(block) }}").render(block=_block(changes))


def test_a_discussion_without_changes_shows_no_section():
    body = _rendered([])

    assert "the root post" in body
    assert "changes" not in body


def test_the_changes_head_links_to_the_whole_discussion():
    body = _rendered([_status("4", "<p>a later reply</p>")])

    assert 'href="https://example.com/statuses/1/discussion">latest in this discussion' in body


def test_the_changes_are_shown_under_the_main_post():
    body = _rendered([_status("4", "<p>a later reply</p>")])

    assert body.index("the root post") < body.index("latest in this discussion") < body.index("a later reply")


def test_every_change_is_shown_with_its_author():
    body = _rendered([_status("4", "<p>first change</p>", acct="bob@remote.example"),
                      _status("5", "<p>second change</p>", acct="carol@elsewhere.example")])

    assert "first change" in body
    assert "second change" in body
    assert "@bob@remote.example" in body
    assert "@carol@elsewhere.example" in body


def test_the_changes_sit_inside_the_discussion_entry():
    body = _rendered([_status("4", "<p>a later reply</p>")])

    assert body.rstrip().endswith("</article>")
    assert body.index('class="changes"') < body.rindex("</article>")


def test_a_boost_is_shown_as_an_activity_in_the_discussion():
    body = _rendered([_boost("7", _status("4", "<p>a shared reply</p>"), acct="dora@remote.example")])

    assert 'class="boost-who">dora</span> shared' in body
    assert 'class="e-content not-expandable"><p>a shared reply</p>' in body


def test_a_boost_of_what_the_block_already_shows_names_only_the_booster():
    shown = _status("1", "<p>the root post</p>", acct="alice")
    body = _rendered([_boost("7", shown, acct="dora@remote.example")])

    assert 'class="boost-who">dora</span> shared' in body
    assert 'class="e-content part-content"><p>the root post</p>' in body
    assert 'class="e-content not-expandable"><p>the root post</p>' not in body


def test_a_boost_and_a_reply_sit_side_by_side_as_changes():
    body = _rendered([_boost("7", _status("4", "<p>a shared reply</p>")),
                      _status("5", "<p>a plain reply</p>", acct="carol@elsewhere.example")])

    assert body.count('class="change"') == 2
    assert body.index("a shared reply") < body.index("a plain reply")

