# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest
from bs4 import BeautifulSoup

from profed.components.client.templating import build_environment, standard_templates


@pytest.fixture(autouse=True)
def a_domain(monkeypatch):
    monkeypatch.setattr("profed.components.client.templating.domain", lambda: "example.com")


def account(**changes):
    return {"id": "1",
            "username": "alice",
            "acct": "alice",
            "display_name": "Alice",
            "url": "https://example.com/@alice",
            "created_at": "2026-01-15T10:00:00+00:00",
            "statuses_count": 0,
            "following_count": 0,
            "followers_count": 0,
            **changes}


def profile(**context):
    def template():
        return build_environment(standard_templates(), None).get_template("profile.html")
    return BeautifulSoup(template().render(statuses=[], handle="alice", **context), "html.parser")


def test_the_own_profile_links_to_the_editor():
    assert profile(account=account(), current_acct="alice").select("a.edit-profile")[0]["href"] == "/profile/edit"


def test_the_own_profile_with_a_resume_links_to_the_editor_too():
    shown = profile(account=account(resume={"skills": [{"name": "Welding"}]}), current_acct="alice")

    assert shown.select("a.edit-profile") != []


def test_another_profile_does_not_link_to_the_editor():
    assert profile(account=account(), current_acct="bob").select("a.edit-profile") == []


def test_an_anonymous_visitor_gets_no_editor_link():
    assert profile(account=account()).select("a.edit-profile") == []


def test_skills_are_shown_without_projects():
    shown = profile(account=account(resume={"experience": [{"name": "Engineer"}], "skills": [{"name": "Welding"}]}))

    assert [skill.get_text() for skill in shown.select("ul.skills li")] == ["Welding"]


def test_the_person_card_carries_the_qualified_handle():
    assert [handle["value"] for handle in profile(account=account()).select(".h-card data.p-nickname")] == [
        "alice@example.com"]


def test_the_person_card_with_a_resume_carries_the_handle_too():
    shown = profile(account=account(acct="alice@remote.example", resume={"skills": [{"name": "Welding"}]}))

    assert [handle["value"] for handle in shown.select(".h-card data.p-nickname")] == ["alice@remote.example"]

