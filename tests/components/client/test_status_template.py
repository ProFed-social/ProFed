# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import mf2py
import pytest
from unittest.mock import patch
from profed.components.client import templating
from profed.components.client.templating import build_environment, standard_templates


STATUS = {"id": "1",
          "content": "<p>Hallo Welt</p>",
          "created_at": "2026-01-01T10:00:00.000Z",
          "url": "https://example.com/@alice/1",
          "uri": "https://example.com/actors/alice/notes/1",
          "reblogs_count": 2,
          "favourites_count": 5,
          "tags": [{"name": "python", "url": "https://example.com/tags/python"},
                   {"name": "fediverse", "url": "https://example.com/tags/fediverse"}],
          "account": {"url": "https://example.com/@alice",
                      "acct": "alice",
                      "display_name": "Alice",
                      "username": "alice",
                      "avatar": ""}}

BOOSTER = {"url": "https://example.com/@bob", "acct": "bob", "display_name": "Bob", "username": "bob", "avatar": ""}


def _render(status=STATUS, **context):
    environment = build_environment(standard_templates(), None)
    return environment.get_template("status.html").render(status=status, **context)


def _parse(status=STATUS, **context):
    return mf2py.parse(doc=f"<div class=\"h-feed\">{_render(status, **context)}</div>")


@pytest.fixture(autouse=True)
def domain():
    with patch.object(templating, "domain", lambda: "example.com"):
        yield


@pytest.fixture
def entry():
    return _parse()["items"][0]["children"][0]


def test_status_is_an_h_entry(entry):
    assert "h-entry" in entry["type"]


def test_status_is_a_note_and_carries_no_name(entry):
    assert entry["properties"].get("name") is None


def test_status_exposes_its_permalink_as_url(entry):
    assert entry["properties"]["url"] == ["https://example.com/statuses/1"]


def test_status_exposes_the_activity_uri_as_uid(entry):
    assert entry["properties"]["uid"] == ["https://example.com/actors/alice/notes/1"]


def test_status_publishes_its_creation_time(entry):
    assert entry["properties"]["published"] == ["2026-01-01T10:00:00Z"]


def test_status_keeps_the_content_as_e_content(entry):
    assert "Hallo Welt" in entry["properties"]["content"][0]["html"]


def test_hashtags_become_categories(entry):
    assert entry["properties"]["category"] == ["python", "fediverse"]


def test_categories_omit_the_leading_hash(entry):
    assert all(not c.startswith("#") for c in entry["properties"]["category"])


def test_hashtag_links_carry_rel_tag():
    assert _parse()["rels"]["tag"] == ["https://example.com/tags/python", "https://example.com/tags/fediverse"]


def test_a_status_without_tags_has_no_categories():
    entry = _parse({**STATUS, "tags": []})["items"][0]["children"][0]

    assert entry["properties"].get("category") is None


def test_the_author_is_an_h_card(entry):
    assert "h-card" in entry["properties"]["author"][0]["type"]


def test_the_author_card_exposes_its_url(entry):
    assert entry["properties"]["author"][0]["properties"]["url"] == ["https://example.com/@alice"]


def test_the_author_link_carries_rel_author():
    assert _parse()["rels"]["author"] == ["https://example.com/@alice"]


def test_a_hidden_author_leaves_no_author_property():
    entry = _parse(show_author=False)["items"][0]["children"][0]

    assert entry["properties"].get("author") is None


def test_the_hashtag_name_is_escaped():
    status = {**STATUS, "tags": [{"name": "<script>", "url": "https://example.com/tags/x"}]}

    assert "<script>" not in _render(status)


def test_the_author_avatar_is_marked_as_u_photo():
    status = {**STATUS, "account": {**STATUS["account"], "avatar": "https://example.com/a.png"}}
    entry = _parse(status)["items"][0]["children"][0]

    photo = entry["properties"]["author"][0]["properties"]["photo"][0]

    assert photo["value"] == "https://example.com/a.png"


def test_a_missing_avatar_leaves_no_photo(entry):
    assert entry["properties"]["author"][0]["properties"].get("photo") is None


def test_the_author_name_falls_back_to_the_username():
    status = {**STATUS, "account": {**STATUS["account"], "display_name": ""}}
    entry = _parse(status)["items"][0]["children"][0]

    assert entry["properties"]["author"][0]["properties"]["name"] == ["alice"]


def test_a_boost_renders_the_original_post_as_the_entry():
    boost = {**STATUS, "content": "", "reblog": STATUS, "account": BOOSTER}
    entry = _parse(boost)["items"][0]["children"][0]

    assert "Hallo Welt" in entry["properties"]["content"][0]["html"]
    assert entry["properties"]["author"][0]["properties"]["name"] == ["Alice"]


def test_a_boost_names_the_booster_in_the_header():
    boost = {**STATUS, "content": "", "reblog": STATUS, "account": BOOSTER}
    rendered = _render(boost)

    assert "Bob" in rendered
    assert "shared" in rendered


def test_a_boost_shows_the_original_author_even_when_authors_are_hidden():
    boost = {**STATUS, "content": "", "reblog": STATUS, "account": BOOSTER}
    entry = _parse(boost, show_author=False)["items"][0]["children"][0]

    assert entry["properties"].get("author") is not None


def test_a_reply_keeps_its_own_content_and_shows_the_replied_to_handle():
    reply = {**STATUS,
             "in_reply_to_id": "99",
             "in_reply_to_account_id": "42",
             "mentions": [{"id": "42", "acct": "bob@remote.example", "username": "bob", "url": ""}]}
    rendered = _render(reply)
    entry = _parse(reply)["items"][0]["children"][0]

    assert "Hallo Welt" in entry["properties"]["content"][0]["html"]
    assert "responded to" in rendered
    assert "@bob@remote.example" in rendered


def test_content_starts_collapsible_with_both_toggles():
    rendered = _render(STATUS)

    assert "e-content not-expandable" in rendered
    assert 'class="show-more"' in rendered
    assert 'class="show-less"' in rendered


def test_the_menu_offers_deleting_an_own_status():
    rendered = _render(STATUS, current_acct="alice")

    assert 'hx-delete="/statuses/' in rendered
    assert ">Delete</button>" in rendered


def picture() -> dict:
    return {"id": "m", "type": "image", "url": "https://example.com/m", "preview_url": "https://example.com/m"}


def test_the_menu_offers_deleting_a_status_with_its_files():
    rendered = _render({**STATUS, "media_attachments": [picture()]}, current_acct="alice")

    assert 'hx-delete="/statuses/1"' in rendered
    assert 'hx-delete="/statuses/1?files=true"' in rendered


def test_a_status_without_files_is_only_deleted():
    assert "files=true" not in _render(STATUS, current_acct="alice")


def test_the_menu_omits_deleting_a_foreign_status_with_its_files():
    assert "hx-delete" not in _render({**STATUS, "media_attachments": [picture()]}, current_acct="bob@remote.example")


def test_the_menu_omits_deleting_a_foreign_status():
    rendered = _render(STATUS, current_acct="bob@remote.example")

    assert "hx-delete" not in rendered
    assert ">Delete</button>" not in rendered


def test_the_menu_omits_deleting_for_an_anonymous_visitor():
    rendered = _render(STATUS)

    assert "hx-delete" not in rendered


def test_the_menu_is_a_native_popover_that_works_without_javascript():
    rendered = _render(STATUS, current_acct="alice")

    assert 'popovertarget="menu-1"' in rendered
    assert '<ul popover id="menu-1" class="action-menu-items">' in rendered


def test_the_timestamp_is_colloquial_and_carries_the_exact_time_as_a_tooltip():
    rendered = _render(STATUS)

    assert 'title="2026-01-01 10:00"' in rendered
    assert 'datetime="2026-01-01T10:00:00.000Z"' in rendered
    assert " ago" in rendered


def test_the_timestamp_is_no_longer_a_link():
    rendered = _render(STATUS)

    assert "permalink" not in rendered


def test_the_entry_url_comes_from_the_menu_permalink(entry):
    assert entry["properties"]["url"] == ["https://example.com/statuses/1"]


def test_a_reply_without_a_known_target_still_reads_as_a_sentence():
    body = _render({**STATUS, "in_reply_to_id": "7", "mentions": []})

    assert "responded to a post" in body


def test_a_reply_names_whom_it_answers_when_known():
    body = _render({**STATUS, "in_reply_to_id": "7", "mentions": [{"acct": "bob@remote.example"}]})

    assert "@bob@remote.example" in body
    assert "responded to a post" not in body


def test_the_entry_url_points_at_our_own_page(entry):
    assert entry["properties"]["url"] == ["https://example.com/statuses/1"]


def test_the_menu_offers_no_separate_discussion_any_more():
    assert "/discussion" not in _render(STATUS)


def test_a_post_leads_to_the_center_of_its_discussion():
    assert '<article class="h-entry status entry" data-href="https://example.com/statuses/1#status-1">' in _render()


def test_a_boost_leads_to_the_shared_post():
    body = _render({"id": "9", "account": BOOSTER, "reblog": STATUS})

    assert 'data-href="https://example.com/statuses/1#status-1"' in body
    assert "statuses/9#status-9" not in body


def test_a_local_post_offers_no_original_elsewhere():
    assert "Original" not in _render(STATUS)


def test_a_local_post_with_a_full_handle_offers_no_original_elsewhere():
    assert "Original" not in _render({**STATUS,
                                      "url": "https://example.com/@alice/1",
                                      "account": {**STATUS["account"], "acct": "alice@example.com"}})


def test_a_remote_post_offers_the_original_next_to_our_page():
    body = _render({**STATUS,
                    "url": "https://remote.example/@bob/9",
                    "account": {**STATUS["account"], "acct": "bob@remote.example"}})

    assert 'href="https://example.com/statuses/1">View post' in body
    assert 'href="https://remote.example/@bob/9">Original' in body

