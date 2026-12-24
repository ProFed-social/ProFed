# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from functools import cache
import logging

import httpx
import pytest
from bs4 import BeautifulSoup
from fastapi import FastAPI

from profed.components.client import profile, templating

from _fakes import configured


@cache
def rendering():
    return templating.build_environment(templating.standard_templates(), None)


def _resp(status_code, **kwargs):
    return httpx.Response(status_code, request=httpx.Request("GET", "https://test.local/api"), **kwargs)


class _FakeClient:
    def __init__(self, responses):
        self._responses = responses

    async def get(self, path, **kwargs):
        for marker, response in self._responses.items():
            if marker in path:
                return response

        return _resp(404)


def _app(monkeypatch, responses):
    monkeypatch.setattr(profile, "api_client", lambda: _FakeClient(responses))
    monkeypatch.setattr(profile, "environment", rendering)

    app = FastAPI()
    app.include_router(profile.router)

    return app


def _account():
    return {"id": "1",
            "username": "alice",
            "acct": "alice@example.test",
            "display_name": "Alice",
            "note": "<p>hi</p>",
            "url": "https://example.test/@alice",
            "avatar": None,
            "header": None,
            "statuses_count": 2,
            "following_count": 5,
            "followers_count": 7,
            "created_at": "2026-01-15T10:00:00+00:00",
            "resume": {"experience": [{"name": "Engineer",
                                       "organization": "Acme",
                                       "start": "2020",
                                       "end": "2024",
                                       "description": "Built things"}],
                       "education": [],
                       "projects": [{"name": "Demo",
                                     "description": "<p>A <b>cool</b> project</p>"
                                                    "<script>steal()</script>"}],
                       "skills": [{"name": "Python"}]}}


def _posts():
    return [{"id": "10",
             "content": "<p>first post</p>",
             "created_at": "2026-02-01T09:00:00+00:00",
             "reblogs_count": 1,
             "favourites_count": 3},
            {"id": "11",
             "content": "<p>second</p>",
             "created_at": "2026-02-02T09:00:00+00:00",
             "reblogs_count": 0,
             "favourites_count": 0}]


async def _fetch(app, path):
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="https://test.local") as client:
        return await client.get(path)


async def test_profile_renders_header_cv_and_posts(monkeypatch):
    app = _app(monkeypatch, {"lookup": _resp(200, json=_account()), "statuses": _resp(200, json=_posts())})

    response = await _fetch(app, "/@alice")

    assert response.status_code == 200
    body = response.text
    assert "Alice" in body
    assert "@alice@example.test" in body
    assert "<p>hi</p>" in body
    assert "Engineer" in body and "Acme" in body
    assert "Python" in body
    assert "<p>first post</p>" in body
    assert "<p>A <b>cool</b> project</p>" in body
    assert "steal()" not in body
    assert "Followers" in body


async def test_profile_returns_404_for_unknown_account(monkeypatch):
    app = _app(monkeypatch, {"lookup": _resp(404, json={"detail": "x"})})

    response = await _fetch(app, "/@ghost")

    assert response.status_code == 404


async def test_profile_renders_without_posts_and_logs_when_statuses_fail(monkeypatch, caplog):
    app = _app(monkeypatch, {"lookup": _resp(200, json=_account()), "statuses": _resp(500, text="boom")})

    with caplog.at_level(logging.WARNING):
        response = await _fetch(app, "/@alice")

    assert response.status_code == 200
    assert "No posts yet." in response.text
    assert any("statuses" in record.getMessage() and "500" in record.getMessage()
               for record in caplog.records)


def test_status_fragment_author_block_is_optional():
    status = {"content": "<p>x</p>",
              "created_at": "2026-01-01T00:00:00+00:00",
              "reblogs_count": 0,
              "favourites_count": 0,
              "account": {"display_name": "Bob",
                          "username": "bob",
                          "acct": "bob@remote.tld",
                          "url": "https://remote.tld/@bob",
                          "avatar": None}}

    template = rendering().get_template("status.html")

    assert "Bob" in template.render(status=status)
    shown = template.render(status=status, show_author=True)
    assert "@bob@remote.tld" in shown
    assert "p-author" not in template.render(status=status, show_author=False)


def test_a_remote_author_links_to_the_local_profile():
    status = {"content": "<p>x</p>",
              "created_at": "2026-01-01T00:00:00+00:00",
              "reblogs_count": 0,
              "favourites_count": 0,
              "account": {"display_name": "Bob",
                          "username": "bob",
                          "acct": "bob@remote.tld",
                          "url": "https://remote.tld/@bob",
                          "avatar": None}}

    shown = rendering().get_template("status.html").render(status=status, show_author=True)

    assert 'href="https://example.com/@bob@remote.tld"' in shown
    assert 'href="https://remote.tld/@bob"' not in shown


def test_status_fragment_respond_button_carries_the_reply_target():
    status = {"id": "55",
              "content": "<p>hi there</p>",
              "created_at": "2026-01-01T00:00:00+00:00",
              "reblogs_count": 0,
              "favourites_count": 0,
              "account": {"display_name": "Bob", "username": "bob"}}

    out = rendering().get_template("status.html").render(status=status, show_author=True)

    assert "reply-trigger" in out
    assert 'data-reply-id="55"' in out
    assert 'data-reply-name="Bob"' in out


def test_the_reply_target_names_the_author_where_the_page_hides_the_author_line():
    status = {"id": "55",
              "content": "<p>hi there</p>",
              "created_at": "2026-01-01T00:00:00+00:00",
              "reblogs_count": 0,
              "favourites_count": 0,
              "account": {"display_name": "Bob", "username": "bob"}}

    out = rendering().get_template("status.html").render(status=status, show_author=False)

    assert 'data-reply-name="Bob"' in out


def test_masthead_nav_when_logged_in():
    out = rendering().get_template("base.html").render(current_username="alice", login_url="/login?next=%2F%40alice")
    assert '<a href="/@alice">My profile</a>' in out
    assert "/settings" in out and "/logout" in out
    assert ">Login</a>" not in out and "/login?next=" not in out


def test_masthead_nav_when_logged_out():
    out = rendering().get_template("base.html").render(current_username=None, login_url="/login?next=%2F%40bob")
    assert '<a href="/login?next=%2F%40bob">Login</a>' in out
    assert "My profile" not in out
    assert "/settings" not in out and "/logout" not in out


def test_a_narrow_screen_gets_a_menu_button_for_the_one_nav():
    out = rendering().get_template("base.html").render(current_username="alice", login_url="/login")

    assert 'popovertarget="masthead-nav"' in out
    assert 'popover id="masthead-nav"' in out
    assert out.count('<a href="/@alice">My profile</a>') == 1


rendering().filters["sanitize"] = templating.sanitize_html


async def test_profile_render_sanitizes_malicious_note(monkeypatch):
    account = _account()
    account["note"] = "<p>ok</p><script>alert(1)</script>"
    app = _app(monkeypatch, {"lookup": _resp(200, json=account), "statuses": _resp(200, json=[])})
    response = await _fetch(app, "/@alice")
    assert "<p>ok</p>" in response.text
    assert "<script>" not in response.text


def _organization(handle="acme_", host="test.local"):
    return {**_account(), "username": handle, "acct": f"{handle}@{host}", "url": f"https://{host}/@{handle}"}


async def _asked_for(monkeypatch, path, account):
    app = _app(monkeypatch, {"lookup": _resp(200, json=account), "statuses": _resp(200, json=[])})

    with configured({"profed": {"run": ""}, "web_server": {"domain": "test.local"}}):
        return await _fetch(app, path)


@pytest.mark.parametrize("path, target", [("/@amce_", "/@acme_"),
                                          ("/@amce_@test.local", "/@acme_"),
                                          ("/@amce_/feed.xml", "/@acme_/feed.xml")])
async def test_a_former_handle_leads_to_the_current_page(monkeypatch, path, target):
    response = await _asked_for(monkeypatch, path, _organization())

    assert (response.status_code, response.headers["location"]) == (302, target)


@pytest.mark.parametrize("path, account", [("/@acme_", _organization()),
                                           ("/@acme_@test.local", _organization()),
                                           ("/@acme_/feed.xml", _organization()),
                                           ("/@alice", {**_account(), "acct": "alice@test.local"}),
                                           ("/@Alice", {**_account(), "acct": "alice@test.local"}),
                                           ("/@amce_@other.example", _organization(host="other.example"))])
async def test_every_other_page_is_shown_where_it_was_asked_for(monkeypatch, path, account):
    assert (await _asked_for(monkeypatch, path, account)).status_code == 200


def _successor():
    return {**_account(), "username": "alice", "acct": "alice@new.example", "display_name": "Alice Example"}


async def test_an_account_that_moved_leads_to_the_new_one(monkeypatch):
    response = await _asked_for(monkeypatch, "/@alice@example.test", {**_account(), "moved": _successor()})
    [notice] = BeautifulSoup(response.text, "html.parser").select(".moved-notice")
    [link] = notice.select("a")

    assert "Alice has moved to a new account:" in notice.get_text()
    assert link["href"] == "https://test.local/@alice@new.example"
    assert [part.get_text() for part in link.select(".identity-name, .acct")] == ["Alice Example", "@alice@new.example"]


@pytest.mark.parametrize("account", [_account(), {**_account(), "moved": None}])
async def test_an_account_that_stayed_has_no_such_notice(monkeypatch, account):
    assert "moved-notice" not in (await _asked_for(monkeypatch, "/@alice@example.test", account)).text

