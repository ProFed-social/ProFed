# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import mf2py
import pytest
from bs4 import BeautifulSoup

from profed.components.client import templating
from profed.components.client.templating import build_environment, standard_templates


@pytest.fixture(autouse=True)
def a_domain(monkeypatch):
    monkeypatch.setattr(templating, "domain", lambda: "example.com")


def organization() -> dict:
    return {"url": "https://example.com/actors/amce_",
            "acct": "amce_",
            "username": "amce_",
            "display_name": "AMCE Solutions",
            "avatar": None}


def member(name: str = "Alice Example", username: str = "alice") -> dict:
    return {"url": f"https://example.com/actors/{username}",
            "acct": username,
            "username": username,
            "display_name": name,
            "avatar": "https://example.com/media/alice.png"}


def post(status_id: str = "1", *members: dict, account: dict | None = None) -> dict:
    return {"id": status_id,
            "uri": f"https://example.com/actors/amce_/notes/{status_id}",
            "url": f"https://example.com/actors/amce_/notes/{status_id}",
            "created_at": "2026-12-21T10:00:00+00:00",
            "content": f"<p>Post {status_id}</p>",
            "visibility": "public",
            "spoiler_text": "",
            "sensitive": False,
            "media_attachments": [],
            "mentions": [],
            "tags": [],
            "account": account or organization(),
            "profed": {"attributed_to": list(members)} if members else {}}


def environment():
    return build_environment(standard_templates(), None)


def status_page(status: dict) -> str:
    return environment().get_template("status.html").render(status=status)


def soup(html: str) -> BeautifulSoup:
    return BeautifulSoup(html, "html.parser")


def words(node) -> str:
    return " ".join(node.get_text(" ").split())


def one(node, selector: str):
    [found] = node.select(selector)
    return found


def test_a_post_for_an_organization_says_who_wrote_it():
    byline = one(soup(status_page(post("1", member()))), ".status-head .byline")

    assert words(byline) == "by Alice Example"


def test_the_member_links_to_the_profile_here_with_a_small_picture():
    card = one(soup(status_page(post("1", member()))), ".byline .h-card")

    assert (card["href"], card["rel"], one(card, "img.u-photo")["src"]) == (
        "https://example.com/@alice", ["author"], "https://example.com/media/alice.png")


def test_a_member_without_a_picture_shows_initials():
    assert words(one(soup(status_page(post("1", {**member(), "avatar": None}))), ".byline .avatar-fallback")) == "AL"


def entry_of(html: str) -> dict:
    def checked(parsed) -> dict:
        assert isinstance(parsed, dict)
        return parsed

    [entry] = checked(mf2py.parse(doc=f'<div class="h-feed">{html}</div>'))["items"][0]["children"]
    return entry


def test_the_post_has_the_organization_and_the_member_as_authors():
    entry = entry_of(status_page(post("1", member())))

    assert [author["properties"]["name"] for author in entry["properties"]["author"]] == [["AMCE Solutions"],
                                                                                          ["Alice Example"]]


def test_a_post_without_a_member_names_no_one_else():
    assert soup(status_page(post("1"))).select(".byline") == []


def test_several_members_are_named_one_after_the_other():
    byline = one(soup(status_page(post("1", member(), member("Bob Builder", "bob")))), ".byline")

    assert words(byline) == "by Alice Example , Bob Builder"


def rendered_from(source: str, **context) -> BeautifulSoup:
    return soup(environment().from_string(source).render(**context))


def block(*parts: dict) -> BeautifulSoup:
    return rendered_from('{% from "block.html" import timeline_block %}{{ timeline_block(block) }}',
                         block={"parts": list(parts), "changes": [], "more": 0})


def test_a_thread_names_the_member_in_its_head():
    rendered = block(post("1", member()), post("2", member()))

    assert ([words(byline) for byline in rendered.select(".byline")],
            [part.select(".byline") for part in rendered.select(".thread-part")]) == (["by Alice Example"], [[], []])


def test_a_part_written_by_another_member_says_so():
    rendered = block(post("1", member()), post("2", member("Bob Builder", "bob")))

    assert [words(byline) for part in rendered.select(".thread-part") for byline in part.select(".byline")] == [
        "by Bob Builder"]


def test_a_part_without_a_member_after_one_with_a_member_names_no_one():
    rendered = block(post("1", member()), post("2"))

    assert [part.select(".byline") for part in rendered.select(".thread-part")] == [[], []]


def discussion(*parts: dict) -> BeautifulSoup:
    return rendered_from('{% from "discussion.html" import unit %}{{ unit(parts) }}', parts=list(parts))


def test_a_thread_in_a_discussion_names_its_members_the_same_way():
    rendered = discussion(post("1", member()), post("2", member("Bob Builder", "bob")))

    assert ([words(byline) for byline in rendered.select(".thread > .status-head .byline")],
            [words(byline) for part in rendered.select(".thread-part") for byline in part.select(".byline")]) == (
        ["by Alice Example"], ["by Bob Builder"])


def message(status_id: str, *members: dict, own: bool = False, account: dict | None = None) -> dict:
    return {**post(status_id, *members, account=account), "own": own, "reply_to": None}


def chat(*messages: dict) -> BeautifulSoup:
    def page(template) -> BeautifulSoup:
        return soup(template.render(messages=list(messages), following=None, active_id="9"))

    return page(environment().get_template("conversation_messages_page.html"))


def test_a_message_for_an_organization_names_the_member_after_the_organization():
    assert [words(name) for name in chat(message("1", member())).select(".msg-name")] == [
        "AMCE Solutions · by Alice Example"]


def test_a_new_member_starts_a_new_run():
    rendered = chat(message("1", member()), message("2", member()), message("3", member("Bob Builder", "bob")))

    assert ([words(name) for name in rendered.select(".msg-name")],
            ["msg--run-start" in entry["class"] for entry in rendered.select(".msg")]) == (
        ["AMCE Solutions · by Alice Example", "AMCE Solutions · by Bob Builder"], [True, False, True])


def test_messages_sent_as_the_organization_say_which_member_wrote_them():
    rendered = chat(message("1", member(), own=True), message("2", member("Bob Builder", "bob"), own=True))

    assert [words(name) for name in rendered.select(".msg-name")] == ["by Alice Example", "by Bob Builder"]


def test_own_messages_without_a_member_have_no_name():
    assert chat(message("1", own=True)).select(".msg-name") == []


def test_without_the_author_the_member_is_shown_but_not_made_the_author():
    html = environment().from_string('{% from "status.html" import status_entry %}'
                                     '{{ status_entry(status, show_author=false) }}').render(status=post("1", member()))
    entry = entry_of(html)

    assert (words(one(soup(html), ".byline")), "author" in entry["properties"]) == ("by Alice Example", False)

