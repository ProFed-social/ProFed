# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import re
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import httpx
import pytest
from fastapi import FastAPI

from profed.components.client import auth, statuses, templating

STYLE_CSS = Path(__file__).parents[3] / "src/profed/components/client/static/style.css"

_ENV = templating.build_environment(templating.STANDARD_TEMPLATES, None)


@pytest.fixture(autouse=True)
def a_domain(monkeypatch):
    monkeypatch.setattr("profed.components.client.templating.domain", lambda: "test.local")


def _app(monkeypatch):
    monkeypatch.setattr(statuses, "environment", lambda: _ENV)
    monkeypatch.setattr(templating, "domain", lambda: "test.local")

    app = FastAPI()
    app.include_router(statuses.router)

    return app


async def _fetch(app, path):
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="https://test.local") as client:
        return await client.get(path)


def _resp(status=200, json_data=None):
    r = Mock()
    r.status_code = status
    r.json = Mock(return_value=json_data)
    r.text = ""
    r.headers = {}
    return r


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


def _node(id, content, replies=()):
    return {"status": _status(id, content), "replies": list(replies)}


def _login(monkeypatch, username="alice", token="tok"):
    monkeypatch.setattr(auth, "current_user_optional",
                        AsyncMock(return_value={"username": username,
                                                "acct": f"{username}@test.local",
                                                "token": token}))


def _tree(monkeypatch, nodes, status=200):
    client = Mock(get=AsyncMock(return_value=_resp(status, nodes)))
    monkeypatch.setattr(statuses, "api_client", lambda: client)
    return client


async def test_the_page_redirects_an_anonymous_visitor_to_login(monkeypatch):
    response = await _fetch(_app(monkeypatch), "/statuses/1/discussion")

    assert response.status_code == 303
    assert response.headers["location"].startswith("/login?next=")


async def test_the_page_asks_the_api_with_the_session_token(monkeypatch):
    _login(monkeypatch)
    client = _tree(monkeypatch, [_node("1", "<p>the root post</p>")])

    await _fetch(_app(monkeypatch), "/statuses/1/discussion")

    client.get.assert_awaited_once_with("/api/profed/statuses/1/discussion", token="tok")


async def test_the_page_shows_the_replies_nested_under_their_parent(monkeypatch):
    _login(monkeypatch)
    _tree(monkeypatch, [_node("1",
                              "<p>the root post</p>",
                              [_node("2", "<p>a reply</p>", [_node("3", "<p>a reply to the reply</p>")])])])

    body = (await _fetch(_app(monkeypatch), "/statuses/1/discussion")).text

    assert body.count('class="discussion-replies"') == 2
    assert body.index("the root post") < body.index("a reply") < body.index("a reply to the reply")


async def test_a_leaf_gets_no_reply_list(monkeypatch):
    _login(monkeypatch)
    _tree(monkeypatch, [_node("1", "<p>the root post</p>")])

    body = (await _fetch(_app(monkeypatch), "/statuses/1/discussion")).text

    assert "the root post" in body
    assert 'class="discussion-replies"' not in body


async def test_the_post_the_reader_came_from_is_marked(monkeypatch):
    _login(monkeypatch)
    _tree(monkeypatch, [_node("1", "<p>the root post</p>", [_node("2", "<p>a reply</p>")])])

    body = (await _fetch(_app(monkeypatch), "/statuses/2/discussion")).text

    assert body.count('class="discussion-node focused"') == 1
    assert body.index('class="discussion-node">') < body.index('class="discussion-node focused"')


async def test_every_post_in_the_tree_can_be_jumped_to(monkeypatch):
    _login(monkeypatch)
    _tree(monkeypatch, [_node("1", "<p>the root post</p>", [_node("2", "<p>a reply</p>")])])

    body = (await _fetch(_app(monkeypatch), "/statuses/2/discussion")).text

    assert '<li id="status-1" class="discussion-node">' in body
    assert '<li id="status-2" class="discussion-node focused">' in body


async def test_a_discussion_the_api_does_not_know_is_not_found(monkeypatch):
    _login(monkeypatch)
    _tree(monkeypatch, None, status=404)

    assert (await _fetch(_app(monkeypatch), "/statuses/1/discussion")).status_code == 404


def test_the_menu_of_a_post_links_to_its_discussion():
    body = _ENV.get_template("status.html").render(status=_status("7", "<p>a post</p>"),
                                                   current_acct="alice@test.local")

    assert 'href="https://test.local/statuses/7/discussion">View discussion' in body


def test_a_direct_message_offers_no_discussion():
    secret = {**_status("7", "<p>a secret</p>"), "visibility": "direct"}

    body = _ENV.get_template("status.html").render(status=secret, current_acct="alice@test.local")

    assert "View discussion" not in body


def test_the_post_the_tree_was_opened_for_stands_out_on_its_own_ground():
    focused = re.findall(r"^\.discussion-node\.focused > \.status\s*\{([^}]*)\}",
                         STYLE_CSS.read_text(encoding="utf-8"), re.MULTILINE)[0]

    assert "--ground: color-mix(in srgb, var(--accent) 8%, Canvas);" in focused
    assert "background: var(--ground);" in focused


def test_a_jump_into_the_tree_leaves_some_room_above_the_post():
    assert re.search(r"^\.discussion-node \{ scroll-margin-top: 1rem; \}", STYLE_CSS.read_text(encoding="utf-8"),
                     re.MULTILINE)

