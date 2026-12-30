# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import re
from datetime import datetime, timedelta, timezone
from functools import cache
from unittest.mock import AsyncMock, Mock

import httpx
import pytest
from fastapi import FastAPI

from profed.components.client import auth, conversations, posting, templating


@cache
def rendering():
    return templating.build_environment(templating.standard_templates(), None)


def _app(monkeypatch):
    monkeypatch.setattr(conversations, "environment", rendering)

    app = FastAPI()
    app.include_router(conversations.router)

    return app


async def _fetch(app, path):
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="https://test.local") as client:
        return await client.get(path)


async def _post(app, path, data):
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="https://test.local") as client:
        return await client.post(path, data=data)


def _resp(status=200, json_data=None, following=None):
    r = Mock()
    r.status_code = status
    r.json = Mock(return_value=json_data)
    r.text = ""
    r.headers = ({"Link": f'<https://test.local/api/v1/conversations/42/messages?{following}>; rel="next"'}
                 if following else
                 {})
    return r


def _login(monkeypatch, username="christof", token="tok"):
    session = {"username": username, "acct": f"{username}@example.com", "token": token}
    monkeypatch.setattr(auth, "current_user_optional", AsyncMock(return_value=session))


def _status(status_id="1",
            content="hello",
            created_at="2026-07-15T10:00:00Z",
            acct="bob@remote.example",
            username="bob",
            display_name="Bob",
            account_url=None):
    return {"id": status_id,
            "content": f"<p>{content}</p>",
            "created_at": created_at,
            "reblogs_count": 0,
            "favourites_count": 0,
            "visibility": "direct",
            "in_reply_to_id": None,
            "reblog": None,
            "uri": f"https://remote.example/{status_id}",
            "url": f"https://remote.example/{status_id}",
            "account": {"url": account_url or f"https://remote.example/@{username}",
                        "acct": acct,
                        "username": username,
                        "display_name": display_name,
                        "avatar": None}}


def _conversation(accounts=None):
    return {"id": "42",
            "unread": True,
            "accounts": accounts or [{"username": "bob", "display_name": "Bob"}],
            "last_status": {"content": "<p>last message here</p>",
                            "created_at": "2026-07-15T10:00:00Z"}}


def _api(monkeypatch, conversations_list, messages=None, following=None, following_list=None):
    async def get(path, **kwargs):
        if path == "/api/v1/conversations":
            return _resp(200, conversations_list, following_list)
        if path.endswith("/messages"):
            return _resp(200, messages if messages is not None else [], following)
        return _resp(200, None)
    monkeypatch.setattr(conversations, "api_client", lambda: Mock(get=AsyncMock(side_effect=get)))


async def test_conversation_list_redirects_an_anonymous_visitor_to_login(monkeypatch):
    response = await _fetch(_app(monkeypatch), "/conversations")

    assert response.status_code == 303
    assert response.headers["location"].startswith("/login?next=")


async def test_conversation_list_lists_the_users_conversations(monkeypatch):
    _login(monkeypatch)
    _api(monkeypatch, [_conversation()], messages=[_status("42")])

    response = await _fetch(_app(monkeypatch), "/conversations")

    assert response.status_code == 200
    body = response.text
    assert "Bob" in body
    assert "last message here" in body
    assert "/conversations/42" in body


async def previewed_in_the_list(monkeypatch, **last_status):
    _login(monkeypatch)
    _api(monkeypatch, [{**_conversation(),
                        "last_status": {"content": "", "created_at": "2026-07-15T10:00:00Z", **last_status}}])

    body = (await _fetch(_app(monkeypatch), "/conversations")).text

    return re.findall(r'<span class="conversation-preview[^>]*>([^<]*)</span>', body), body


async def test_the_preview_of_a_message_with_a_warning_shows_the_warning_only(monkeypatch):
    shown, body = await previewed_in_the_list(monkeypatch, content="<p>the ending</p>", spoiler_text="Spoiler & more")

    assert shown == ["CW: Spoiler &amp; more"]
    assert "the ending" not in body


async def test_the_preview_keeps_paragraphs_apart(monkeypatch):
    shown, _ = await previewed_in_the_list(monkeypatch, content="<p>first</p><p>second</p>")

    assert shown == ["first second"]


async def test_the_preview_of_a_message_without_words_names_the_attachment(monkeypatch):
    shown, _ = await previewed_in_the_list(monkeypatch, media_attachments=[{"id": "1"}])

    assert shown == ["Attachment"]


async def test_a_message_without_anything_has_no_preview(monkeypatch):
    shown, body = await previewed_in_the_list(monkeypatch)

    assert shown == []
    assert "conversation-time" in body


async def test_the_list_says_how_long_ago_the_last_message_was_written(monkeypatch):
    written = datetime.now(timezone.utc) - timedelta(minutes=5, seconds=10)

    _, body = await previewed_in_the_list(monkeypatch, content="<p>hi</p>", created_at=written.isoformat())

    assert re.findall(r'<time class="conversation-time"[^>]*title="([^"]*)">([^<]*)</time>', body) == \
        [(written.strftime("%Y-%m-%d %H:%M"), "5 minutes ago")]


async def test_conversation_list_without_conversations_says_so(monkeypatch):
    _login(monkeypatch)
    _api(monkeypatch, [])

    response = await _fetch(_app(monkeypatch), "/conversations")

    assert response.status_code == 200
    assert "No conversations yet" in response.text


async def test_conversation_shows_the_oldest_message_at_the_top(monkeypatch):
    _login(monkeypatch)
    messages = [_status("11", "a later reply", "2026-07-15T10:05:00Z"),
                _status("10", "the root message", "2026-07-15T10:00:00Z")]
    _api(monkeypatch, [_conversation()], messages=messages)

    response = await _fetch(_app(monkeypatch), "/conversations/42")

    assert response.status_code == 200
    body = response.text
    assert "the root message" in body and "a later reply" in body
    assert body.index("the root message") < body.index("a later reply")


async def test_conversation_list_opens_the_topmost_conversation(monkeypatch):
    _login(monkeypatch)
    _api(monkeypatch, [_conversation()], messages=[_status("42", "topmost body")])

    response = await _fetch(_app(monkeypatch), "/conversations")

    assert response.status_code == 200
    body = response.text
    assert "conversations-layout" in body
    assert "topmost body" in body


async def test_conversation_marks_the_logged_in_users_own_messages(monkeypatch):
    _login(monkeypatch)
    messages = [_status("10", "from bob"),
                _status("11",
                        "from me",
                        "2026-07-15T10:05:00Z",
                        acct="christof@example.com",
                        username="christof",
                        display_name="Christof",
                        account_url="https://example.com/@christof")]
    _api(monkeypatch, [_conversation()], messages=messages)

    body = (await _fetch(_app(monkeypatch), "/conversations/42")).text

    assert "msg--own" in body
    assert "msg--other" in body


async def test_a_reply_to_an_own_message_is_marked_as_such(monkeypatch):
    def previewed(acct):
        return {"account": {"acct": acct, "username": acct, "display_name": acct, "url": f"https://x/{acct}"},
                "content": "<p>first</p>"}

    _login(monkeypatch)
    _api(monkeypatch,
         [_conversation()],
         messages=[_reply_msg("3", "https://x/carol", "third", in_reply_to_id="1", reply_to=previewed("bob@x")),
                   _reply_msg("2",
                              "https://x/bob",
                              "second",
                              in_reply_to_id="0",
                              reply_to=previewed("christof@example.com"))])

    messages, _ = await conversations._messages("42", "christof@example.com", "tok")

    assert [message["reply_to"]["own"] for message in messages] == [True, False]


async def test_conversation_groups_consecutive_messages_of_one_author(monkeypatch):
    _login(monkeypatch)
    messages = [_status("10", "first", "2026-07-15T10:00:00Z"), _status("11", "second", "2026-07-15T10:05:00Z")]
    _api(monkeypatch, [_conversation()], messages=messages)

    body = (await _fetch(_app(monkeypatch), "/conversations/42")).text

    assert "msg--run-cont" in body


async def test_conversation_reply_posts_a_direct_reply_to_the_root(monkeypatch):
    _login(monkeypatch)
    posted = {}

    async def post(path, json=None, token=None):
        posted.update(path=path, json=json)
        return _resp(200, _status("99"))
    monkeypatch.setattr(conversations, "api_client",
                        lambda: Mock(post=AsyncMock(side_effect=post),
                                     get=AsyncMock(return_value=_resp(200, []))))

    response = await _post(_app(monkeypatch), "/conversations/42/reply", {"status": "hi"})

    assert posted["json"] == {"status": "hi", "in_reply_to_id": "42", "visibility": "direct"}
    assert response.status_code == 200
    assert "conversation-messages" in response.text


async def test_conversation_list_sizes_a_single_avatar_to_the_full_collage(monkeypatch):
    _login(monkeypatch)
    _api(monkeypatch, [_conversation()])

    body = (await _fetch(_app(monkeypatch), "/conversations")).text

    assert "conversation-avatars--1" in body


async def test_conversation_list_shows_an_avatar_collage_with_overflow_chip(monkeypatch):
    _login(monkeypatch)
    accounts = [{"username": u, "display_name": u.title()}
                for u in ["anna", "bob", "carla", "dan", "eve"]]
    _api(monkeypatch, [_conversation(accounts=accounts)])

    body = (await _fetch(_app(monkeypatch), "/conversations")).text

    assert "conversation-avatars--3" in body
    assert "conversation-avatar--more" in body
    assert "+3" in body
    assert "conversation-participants" in body
    for name in ["Anna", "Bob", "Carla", "Dan", "Eve"]:
        assert name in body


def _reply_msg(status_id, url, content, in_reply_to_id=None, reply_to=None):
    return {"id": status_id,
            "account": {"acct": url.rsplit("/", 1)[-1], "username": url.rsplit("/", 1)[-1],
                        "display_name": url.rsplit("/", 1)[-1].title(), "url": url},
            "content": f"<p>{content}</p>",
            "in_reply_to_id": in_reply_to_id,
            "reply_to": reply_to}


async def test_conversation_view_omits_the_reply_marking_for_a_self_continuation(monkeypatch):
    _login(monkeypatch)
    preview = {"account": {"acct": "bob", "username": "bob", "display_name": "Bob", "url": "https://x/bob"},
               "content": "<p>first</p>"}
    messages = [_reply_msg("2", "https://x/bob", "second", in_reply_to_id="1", reply_to=preview),
                _reply_msg("1", "https://x/bob", "first")]
    _api(monkeypatch, [_conversation()], messages=messages)

    body = (await _fetch(_app(monkeypatch), "/conversations/42")).text

    assert "msg-reply-name" not in body


async def test_conversation_view_shows_the_reply_marking_across_authors(monkeypatch):
    _login(monkeypatch)
    preview = {"account": {"acct": "bob", "username": "bob", "display_name": "Bob", "url": "https://x/bob"},
               "content": "<p>first</p>"}
    messages = [_reply_msg("1", "https://x/bob", "first"),
                _reply_msg("2", "https://x/alice", "second", in_reply_to_id="1", reply_to=preview)]
    _api(monkeypatch, [_conversation()], messages=messages)

    body = (await _fetch(_app(monkeypatch), "/conversations/42")).text

    assert "msg-reply-name" in body


async def test_conversation_reply_targets_an_explicit_message(monkeypatch):
    _login(monkeypatch)
    posted = {}

    async def post(path, json=None, token=None):
        posted.update(json=json)
        return _resp(200, _status("99"))
    monkeypatch.setattr(conversations, "api_client",
                        lambda: Mock(post=AsyncMock(side_effect=post),
                                     get=AsyncMock(return_value=_resp(200, []))))

    await _post(_app(monkeypatch), "/conversations/42/reply", {"status": "hi", "in_reply_to_id": "7"})

    assert posted["json"]["in_reply_to_id"] == "7"


async def test_conversation_view_renders_a_reply_button_with_the_message_id(monkeypatch):
    _login(monkeypatch)
    _api(monkeypatch, [_conversation()], messages=[_reply_msg("7", "https://x/bob", "hallo")])

    body = (await _fetch(_app(monkeypatch), "/conversations/42")).text

    assert "msg-reply-btn" in body
    assert 'data-reply-id="7"' in body
    assert "msg-actions" in body


async def test_a_chat_message_offers_no_bookmark(monkeypatch):
    _login(monkeypatch)
    _api(monkeypatch, [_conversation()], messages=[_reply_msg("7", "https://x/bob", "hallo")])

    body = (await _fetch(_app(monkeypatch), "/conversations/42")).text

    assert 'title="Bookmark"' not in body


async def test_conversation_offers_deleting_an_own_message(monkeypatch):
    _login(monkeypatch)
    mine = _status("11",
                   "from me",
                   acct="christof@example.com",
                   username="christof",
                   display_name="Christof",
                   account_url="https://example.com/@christof")
    _api(monkeypatch, [_conversation()], messages=[mine])

    body = (await _fetch(_app(monkeypatch), "/conversations/42")).text

    assert 'hx-delete="/statuses/11"' in body

    assert 'hx-target="closest .entry"' in body


@pytest.mark.parametrize("attached, offered",
                         [([], False), ([{"id": "m", "type": "image", "url": "https://example.com/m"}], True)])
async def test_conversation_offers_deleting_a_message_with_its_files(monkeypatch, attached, offered):
    _login(monkeypatch)
    mine = _status("11",
                   "from me",
                   acct="christof@example.com",
                   username="christof",
                   display_name="Christof",
                   account_url="https://example.com/@christof")
    _api(monkeypatch, [_conversation()], messages=[{**mine, "media_attachments": attached}])

    body = (await _fetch(_app(monkeypatch), "/conversations/42")).text

    assert ('hx-delete="/statuses/11?files=true"' in body) is offered


async def test_conversation_omits_deleting_a_foreign_message(monkeypatch):
    _login(monkeypatch)
    _api(monkeypatch, [_conversation()], messages=[_status("10", "from bob")])

    body = (await _fetch(_app(monkeypatch), "/conversations/42")).text

    assert "hx-delete" not in body
    assert "action-menu" in body


async def test_a_chat_message_carries_a_reaction_button(monkeypatch):
    _login(monkeypatch)
    _api(monkeypatch, [_conversation()], messages=[_status("11", "hi")])

    body = (await _fetch(_app(monkeypatch), "/conversations/42")).text

    assert 'hx-post="/statuses/11/react"' in body
    assert 'popovertarget="picker-11"' in body


async def test_the_chat_reaction_button_uses_the_message_styling(monkeypatch):
    _login(monkeypatch)
    _api(monkeypatch, [_conversation()], messages=[_status("11", "hi")])

    body = (await _fetch(_app(monkeypatch), "/conversations/42")).text

    assert 'class="msg-action reaction"' in body


async def test_an_own_chat_reaction_replaces_the_heart(monkeypatch):
    _login(monkeypatch)
    message = {**_status("11", "hi"), "pleroma": {"emoji_reactions": [{"name": "🎉", "count": 1, "me": True}]}}
    _api(monkeypatch, [_conversation()], messages=[message])

    body = (await _fetch(_app(monkeypatch), "/conversations/42")).text

    assert 'aria-label="React">🎉' in body
    assert "is-reacted" in body


async def test_a_chat_message_shows_its_reactions_as_a_breakdown(monkeypatch):
    _login(monkeypatch)
    message = {**_status("11", "hi"),
               "pleroma": {"emoji_reactions": [{"name": "🎉", "count": 2, "me": False},
                                               {"name": "🐶", "count": 1, "me": True}]}}
    _api(monkeypatch, [_conversation()], messages=[message])

    body = (await _fetch(_app(monkeypatch), "/conversations/42")).text

    assert '<span class="msg-reactions">' in body
    assert '<span class="msg-reaction" title="🎉">🎉 2</span>' in body
    assert '<span class="msg-reaction is-mine" title="🐶">🐶 1</span>' in body


async def test_an_own_chat_reaction_is_marked_in_the_breakdown(monkeypatch):
    _login(monkeypatch)
    message = {**_status("11", "hi"), "pleroma": {"emoji_reactions": [{"name": "🐶", "count": 1, "me": True}]}}
    _api(monkeypatch, [_conversation()], messages=[message])

    body = (await _fetch(_app(monkeypatch), "/conversations/42")).text

    assert 'class="msg-reaction is-mine"' in body


async def test_a_chat_message_without_reactions_shows_no_breakdown(monkeypatch):
    _login(monkeypatch)
    _api(monkeypatch, [_conversation()], messages=[_status("11", "hi")])

    body = (await _fetch(_app(monkeypatch), "/conversations/42")).text

    assert "msg-reactions" not in body


async def test_the_client_turns_the_newest_first_answer_around(monkeypatch):
    _login(monkeypatch)
    messages = [_status("12", "newest", "2026-07-15T10:10:00Z"),
                _status("11", "middle", "2026-07-15T10:05:00Z"),
                _status("10", "oldest", "2026-07-15T10:00:00Z")]
    _api(monkeypatch, [_conversation()], messages=messages)

    body = (await _fetch(_app(monkeypatch), "/conversations/42")).text

    assert body.index("oldest") < body.index("middle") < body.index("newest")


async def test_the_chat_offers_to_load_older_messages_when_there_are_some(monkeypatch):
    _login(monkeypatch)
    _api(monkeypatch, [_conversation()], messages=[_status("11", "hi", "2026-07-15T10:00:00Z")],
         following="limit=40&max_id=400")

    body = (await _fetch(_app(monkeypatch), "/conversations/42")).text

    assert 'hx-get="/conversations/42/messages/more?following=limit%3D40%26max_id%3D400"' in body
    assert 'hx-trigger="intersect once"' in body
    assert body.index("more--older") < body.index("hi")


async def test_the_oldest_page_offers_nothing_more(monkeypatch):
    _login(monkeypatch)
    _api(monkeypatch, [_conversation()], messages=[_status("11", "hi", "2026-07-15T10:00:00Z")])

    body = (await _fetch(_app(monkeypatch), "/conversations/42")).text

    assert "messages/more" not in body


async def test_loading_older_messages_hands_the_query_back(monkeypatch):
    _login(monkeypatch)
    client = Mock(get=AsyncMock(return_value=_resp(200, [])))
    monkeypatch.setattr(conversations, "api_client", lambda: client)

    await _fetch(_app(monkeypatch), "/conversations/42/messages/more?following=limit%3D40%26max_id%3D400")

    assert client.get.call_args.kwargs["params"] == "limit=40&max_id=400"


async def test_loading_older_messages_renders_only_the_entries(monkeypatch):
    _login(monkeypatch)
    _api(monkeypatch, [_conversation()], messages=[_status("11", "older one", "2026-07-15T10:00:00Z")])

    body = (await _fetch(_app(monkeypatch), "/conversations/42/messages/more?following=limit%3D40")).text

    assert "older one" in body
    assert "<html" not in body
    assert 'id="conversation-messages"' not in body


async def test_the_list_offers_to_load_more_conversations(monkeypatch):
    _login(monkeypatch)
    _api(monkeypatch, [_conversation()], following_list="limit=20&max_id=400")

    body = (await _fetch(_app(monkeypatch), "/conversations")).text

    assert 'hx-get="/conversations/more?following=limit%3D20%26max_id%3D400"' in body


async def test_the_list_cursor_is_not_the_chat_cursor(monkeypatch):
    _login(monkeypatch)
    _api(monkeypatch, [_conversation()], following="limit=40&max_id=77")

    body = (await _fetch(_app(monkeypatch), "/conversations")).text

    assert "/conversations/more?following=" not in body


async def test_loading_more_conversations_hands_the_query_back(monkeypatch):
    _login(monkeypatch)
    client = Mock(get=AsyncMock(return_value=_resp(200, [])))
    monkeypatch.setattr(conversations, "api_client", lambda: client)

    await _fetch(_app(monkeypatch), "/conversations/more?following=limit%3D20%26max_id%3D400")

    assert client.get.call_args.kwargs["params"] == "limit=20&max_id=400"


def _serving(monkeypatch, client):
    monkeypatch.setattr(conversations, "api_client", lambda: client)
    monkeypatch.setattr(posting, "api_client", lambda: client)

    return client


def _sending(monkeypatch, uploads=()):
    posted = []

    async def post(path, json=None, token=None, files=None, data=None):
        posted.append({"path": path, "json": json, "files": files, "data": data})
        return (_resp(200, {"id": uploads[len(posted) - 1]})
                if len(posted) <= len(uploads) else
                _resp(200, _status("99")))

    _serving(monkeypatch, Mock(post=AsyncMock(side_effect=post), get=AsyncMock(return_value=_resp(200, []))))

    return posted


async def _post_multipart(app, path, data, files=None):
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="https://test.local") as client:
        return await client.post(path, data=data, files=files or {})


async def test_a_chat_message_can_carry_an_image_with_its_alt_text(monkeypatch):
    _login(monkeypatch)
    posted = _sending(monkeypatch, uploads=["m1"])

    await _post_multipart(_app(monkeypatch),
                          "/conversations/42/reply",
                          {"status": "schau mal", "media_descriptions": "Ein Diagramm"},
                          {"media": ("a.png", b"a", "image/png")})

    assert posted[0]["path"] == "/api/v1/media"
    assert posted[0]["data"] == {"description": "Ein Diagramm"}
    assert posted[1]["json"]["media_ids"] == ["m1"]


async def test_a_chat_message_passes_on_the_wish_to_keep_private_metadata(monkeypatch):
    _login(monkeypatch)
    posted = _sending(monkeypatch, uploads=["m1"])

    await _post_multipart(_app(monkeypatch),
                          "/conversations/42/reply",
                          {"status": "schau mal", "profed_keep_private": "true"},
                          {"media": ("a.png", b"a", "image/png")})

    assert posted[0]["data"] == {"description": "", "profed_keep_private": "true"}


async def test_a_chat_message_stays_direct_whatever_else_is_set(monkeypatch):
    _login(monkeypatch)
    posted = _sending(monkeypatch)

    await _post(_app(monkeypatch), "/conversations/42/reply",
                {"status": "hi", "visibility": "public", "language": "de"})

    assert posted[0]["json"]["visibility"] == "direct"


async def test_a_chat_message_carries_its_language(monkeypatch):
    _login(monkeypatch)
    posted = _sending(monkeypatch)

    await _post(_app(monkeypatch), "/conversations/42/reply", {"status": "hallo", "language": "de"})

    assert posted[0]["json"]["language"] == "de"


async def test_a_warned_chat_message_is_sensitive(monkeypatch):
    _login(monkeypatch)
    posted = _sending(monkeypatch)

    await _post(_app(monkeypatch), "/conversations/42/reply", {"status": "hi", "spoiler_text": "Spoiler"})

    assert posted[0]["json"]["spoiler_text"] == "Spoiler"
    assert posted[0]["json"]["sensitive"] is True


async def test_a_plain_chat_message_stays_as_lean_as_before(monkeypatch):
    _login(monkeypatch)
    posted = _sending(monkeypatch)

    await _post(_app(monkeypatch), "/conversations/42/reply", {"status": "hi"})

    assert posted[0]["json"] == {"status": "hi", "in_reply_to_id": "42", "visibility": "direct"}


async def test_the_empty_file_part_a_browser_sends_does_not_break_a_chat_message(monkeypatch):
    _login(monkeypatch)
    posted = _sending(monkeypatch)

    response = await _post_multipart(_app(monkeypatch),
                                     "/conversations/42/reply",
                                     {"status": "hi", "in_reply_to_id": "", "spoiler_text": "", "language": ""},
                                     {"media": ("", b"", "application/octet-stream")})

    assert response.status_code == 200
    assert len(posted) == 1
    assert "media_ids" not in posted[0]["json"]

