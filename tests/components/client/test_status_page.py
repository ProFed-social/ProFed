# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from functools import cache
import re
from pathlib import Path
from unittest.mock import AsyncMock, Mock, call

import httpx
import pytest
from fastapi import FastAPI

from profed.components.client import auth, statuses, templating


@cache
def rendering():
    return templating.build_environment(templating.standard_templates(), None)


def style_css() -> Path:
    return Path(__file__).parents[3] / "src/profed/components/client/static/style.css"


@pytest.fixture(autouse=True)
def local_domain(monkeypatch):
    monkeypatch.setattr(templating, "domain", lambda: "test.local")


def _app(monkeypatch):
    monkeypatch.setattr(statuses, "environment", rendering)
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


def _attachment(name):
    return {"id": f"https://test.local/media/{name}",
            "type": "image",
            "mime_type": "image/jpeg",
            "filename": f"{name}.jpg",
            "url": f"https://test.local/media/{name}",
            "description": name,
            "meta": {"original": {"width": 1280, "height": 720}}}


def _status(attachments=0, acct="alice"):
    return {"id": "1",
            "content": "<p>a post with everything on it</p>",
            "created_at": "2026-07-15T10:00:00Z",
            "url": "https://remote.example/@bob/9",
            "uri": "https://remote.example/users/bob/statuses/9",
            "reblogs_count": 0,
            "favourites_count": 0,
            "media_attachments": [_attachment(f"m{n}") for n in range(attachments)],
            "account": {"url": f"https://test.local/@{acct}",
                        "acct": acct,
                        "username": "alice",
                        "display_name": "Alice",
                        "avatar": None}}


def _login(monkeypatch, username="alice", token="tok"):
    monkeypatch.setattr(auth, "current_user_optional",
                        AsyncMock(return_value={"username": username,
                                                "acct": f"{username}@test.local",
                                                "token": token}))


def unit(*parts, parent=None, level=1, quote=None, count=0, others=None):
    return {"parts": [part["id"] for part in parts],
            "quote": quote["id"] if quote else None,
            **({"others": others} if others is not None else {}),
            **({"parent": parent["id"], "level": level, "count": count} if parent else {})}


def structure(focus, ancestors=(), replies=(), cursor=None, count=None):
    return {"ancestors": list(ancestors),
            "focus": {**focus, "count": len(replies) if count is None else count},
            "replies": list(replies),
            "next": cursor}


def api(focus, ancestors=(), descendants=(), shaped=None):
    context = {"ancestors": list(ancestors),
               "descendants": list(descendants),
               "profed": shaped or structure(unit(focus))}

    def answer(path, token):
        return _resp(200, context) if "/context" in path else _resp(200, focus)

    return Mock(get=AsyncMock(side_effect=answer))


async def test_the_page_redirects_an_anonymous_visitor_to_login(monkeypatch):
    response = await _fetch(_app(monkeypatch), "/statuses/1")

    assert response.status_code == 303
    assert response.headers["location"].startswith("/login?next=")


async def test_the_page_asks_for_the_post_and_its_context_with_the_session_token(monkeypatch):
    _login(monkeypatch)
    client = api(_status())
    monkeypatch.setattr(statuses, "api_client", lambda: client)

    await _fetch(_app(monkeypatch), "/statuses/1")

    assert client.get.await_args_list == [call("/api/v1/statuses/1", token="tok"),
                                          call("/api/v1/statuses/1/context?profed_levels=5", token="tok")]


@pytest.mark.parametrize("cookie, levels", [("3", 3), ("9", 5), ("1", 2), ("x", 5), ("", 5)])
async def test_the_levels_come_from_the_cookie_within_two_and_five(monkeypatch, cookie, levels):
    _login(monkeypatch)
    client = api(_status())
    monkeypatch.setattr(statuses, "api_client", lambda: client)

    transport = httpx.ASGITransport(app=_app(monkeypatch))
    async with httpx.AsyncClient(transport=transport,
                                 base_url="https://test.local",
                                 cookies={"profed_tree_levels": cookie}) as browser:
        await browser.get("/statuses/1")

    assert client.get.await_args_list[1] == call(f"/api/v1/statuses/1/context?profed_levels={levels}", token="tok")


async def test_the_page_shows_the_post(monkeypatch):
    _login(monkeypatch)
    monkeypatch.setattr(statuses, "api_client", lambda: api(_status()))

    response = await _fetch(_app(monkeypatch), "/statuses/1")

    assert response.status_code == 200
    assert "a post with everything on it" in response.text


async def test_the_page_shows_every_attachment_without_a_budget(monkeypatch):
    _login(monkeypatch)
    many = _status(attachments=10)
    monkeypatch.setattr(statuses, "api_client", lambda: api(many))

    body = (await _fetch(_app(monkeypatch), "/statuses/1")).text

    assert "media-more" not in body
    for n in range(10):
        assert f"https://test.local/media/m{n}" in body


def test_the_timeline_still_cuts_the_same_post_off():
    body = rendering().get_template("status.html").render(status=_status(attachments=10))

    assert "media-more" in body
    assert "https://test.local/media/m9" not in body


async def test_the_page_offers_to_reply(monkeypatch):
    _login(monkeypatch)
    monkeypatch.setattr(statuses, "api_client", lambda: api(_status()))

    body = (await _fetch(_app(monkeypatch), "/statuses/1")).text

    assert 'class="action respond reply-trigger"' in body
    assert 'data-reply-id="1"' in body


async def test_a_status_the_api_does_not_know_is_not_found(monkeypatch):
    _login(monkeypatch)
    monkeypatch.setattr(statuses, "api_client", lambda: Mock(get=AsyncMock(return_value=_resp(404, None))))

    response = await _fetch(_app(monkeypatch), "/statuses/1")

    assert response.status_code == 404


def post(status_id, acct, parent=None, text=None, **extra):
    return {**_status(acct=acct),
            "id": status_id,
            "content": f"<p>{text or f'post {status_id} by {acct}'}</p>",
            "url": f"https://remote.example/notes/{status_id}",
            "uri": f"https://remote.example/notes/{status_id}",
            "in_reply_to_id": parent,
            "visibility": "public",
            "replies_count": 0,
            "pleroma": {},
            **extra}


async def page(monkeypatch, focus, ancestors=(), descendants=(), shaped=None, path=None, cookie=None):
    _login(monkeypatch)
    client = api(focus, ancestors, descendants, shaped)
    monkeypatch.setattr(statuses, "api_client", lambda: client)
    transport = httpx.ASGITransport(app=_app(monkeypatch))
    async with httpx.AsyncClient(transport=transport,
                                 base_url="https://test.local",
                                 cookies={"profed_tree_levels": cookie} if cookie else {}) as browser:
        return (await browser.get(path or f"/statuses/{focus['id']}")).text


def opening_tag(body, marker):
    return re.findall(r"<[^<>]*" + re.escape(marker) + r"[^<>]*>", body)


A1 = post("1", "alice", text="Kleine Änderungen sind der Kern.")
A2 = post("2", "alice", "1")
B3 = post("3", "bob", "1")
C4 = post("4", "carol", "3")
D5 = post("5", "dora", "4")


async def test_the_ancestors_stand_above_the_post_and_the_replies_below(monkeypatch):
    body = await page(monkeypatch,
                      B3,
                      ancestors=[A1],
                      descendants=[C4],
                      shaped=structure(unit(B3), [unit(A1, others=0)], [unit(C4, parent=B3)]))

    assert body.index("Kleine Änderungen") < body.index('<div class="focus"') < body.index("post 3 by bob")
    assert body.index("post 3 by bob") < body.index("post 4 by carol")
    assert body.index('<ul class="ancestors">') < body.index('<div class="focus"')


async def test_every_post_but_the_one_in_the_center_leads_to_its_own_center(monkeypatch):
    body = await page(monkeypatch,
                      B3,
                      ancestors=[A1],
                      descendants=[C4],
                      shaped=structure(unit(B3), [unit(A1, others=0)], [unit(C4, parent=B3)]))

    assert opening_tag(body, 'id="status-1"')[0].endswith('data-href="https://test.local/statuses/1#status-1">')
    assert opening_tag(body, 'id="status-4"')[0].endswith('data-href="https://test.local/statuses/4#status-4">')
    assert "data-href" not in opening_tag(body, 'id="status-3"')[0]


async def test_the_replies_of_a_reply_are_one_level_deeper(monkeypatch):
    body = await page(monkeypatch,
                      B3,
                      descendants=[C4, D5],
                      shaped=structure(unit(B3), replies=[unit(C4, parent=B3, count=1),
                                                          unit(D5, parent=C4, level=2)]))

    assert '<ul class="tree-replies" id="replies-3" data-depth="1">' in body
    assert '<ul class="tree-replies" id="replies-4" data-depth="2">' in body
    assert body.index('data-depth="2"') < body.index("post 5 by dora")


async def test_a_subtree_the_server_left_out_loads_when_there_is_room(monkeypatch):
    body = await page(monkeypatch,
                      B3,
                      descendants=[C4, D5],
                      shaped=structure(unit(B3), replies=[unit(C4, parent=B3, count=3),
                                                          unit(D5, parent=C4, level=2, count=2)]),
                      cookie="2")

    assert opening_tag(body, 'class="subtree"')[0] == (
        '<a class="subtree" href="https://test.local/statuses/5#status-5" data-level="2" '
        'hx-get="/statuses/5/subtree?level=2"\n   hx-trigger="deeper" hx-swap="outerHTML"\n'
        '   title="2 more replies - open this post in the center"\n'
        '   aria-label="2 more replies, open this post in the center">')
    assert '<ul class="tree-replies" id="replies-5"' not in body


async def test_a_reply_whose_answers_come_on_a_later_page_has_an_empty_list_for_them(monkeypatch):
    body = await page(monkeypatch,
                      B3,
                      descendants=[C4],
                      shaped=structure(unit(B3), replies=[unit(C4, parent=B3, count=2)], cursor="CURSOR"))

    assert re.search(r'<ul class="tree-replies" id="replies-4" data-depth="2">\s*</ul>', body)
    assert 'data-level' not in body


async def test_a_page_with_more_to_come_ends_with_a_sentinel_that_keeps_its_levels(monkeypatch):
    body = await page(monkeypatch,
                      B3,
                      descendants=[C4],
                      shaped=structure(unit(B3), replies=[unit(C4, parent=B3)], cursor="Q1-x_"),
                      cookie="3")

    assert ('<div class="more" hx-get="/statuses/3/more?after=Q1-x_&amp;levels=3"\n'
            '     hx-trigger="revealed" hx-swap="outerHTML">') in body
    assert body.index('id="replies-3"') < body.index('class="more"')


async def test_the_last_page_has_no_sentinel(monkeypatch):
    body = await page(monkeypatch, B3, descendants=[C4], shaped=structure(unit(B3), replies=[unit(C4, parent=B3)]))

    assert 'class="more"' not in body


async def more(monkeypatch, shaped, descendants, path="/statuses/3/more?after=CUR&levels=3"):
    _login(monkeypatch)
    client = api(B3, descendants=descendants, shaped=shaped)
    monkeypatch.setattr(statuses, "api_client", lambda: client)
    return client, (await _fetch(_app(monkeypatch), path)).text


async def test_the_next_page_is_asked_with_the_cursor_and_the_levels_of_the_first(monkeypatch):
    client, _ = await more(monkeypatch, structure(unit(B3)), [])

    assert client.get.await_args_list[1] == call("/api/v1/statuses/3/context?profed_levels=3&profed_after=CUR",
                                                 token="tok")


async def test_the_levels_of_the_next_page_stay_within_two_and_five(monkeypatch):
    client, _ = await more(monkeypatch, structure(unit(B3)), [], "/statuses/3/more?after=CUR&levels=9")

    assert "profed_levels=5&" in client.get.await_args_list[1].args[0]


async def test_the_next_page_appends_each_unit_to_the_list_of_its_parent(monkeypatch):
    six = post("6", "frank", "3")
    replies = [unit(D5, parent=C4, level=2), unit(six, parent=B3)]

    _, body = await more(monkeypatch, structure(unit(B3), replies=replies), [D5, six])

    first = body.index('<ul hx-swap-oob="beforeend:#replies-4">')
    second = body.index('<ul hx-swap-oob="beforeend:#replies-3">')
    assert first < body.index("post 5 by dora") < second < body.index("post 6 by frank")


async def test_the_next_page_nests_what_belongs_together(monkeypatch):
    six = post("6", "frank", "5")
    replies = [unit(D5, parent=C4, level=2, count=1), unit(six, parent=D5, level=3)]

    _, body = await more(monkeypatch, structure(unit(B3), replies=replies), [D5, six])

    assert body.count("hx-swap-oob") == 1
    assert body.index('<ul class="tree-replies" id="replies-5" data-depth="3">') < body.index("post 6 by frank")


async def test_the_next_page_brings_the_sentinel_for_the_one_after(monkeypatch):
    _, body = await more(monkeypatch, structure(unit(B3), replies=[unit(C4, parent=B3)], cursor="NEXT"), [C4])

    assert 'hx-get="/statuses/3/more?after=NEXT&amp;levels=3"' in body


async def test_the_last_page_brings_no_sentinel(monkeypatch):
    _, body = await more(monkeypatch, structure(unit(B3), replies=[unit(C4, parent=B3)]), [C4])

    assert 'class="more"' not in body


async def test_a_subtree_a_narrow_screen_may_hide_is_counted_on_its_parent(monkeypatch):
    body = await page(monkeypatch,
                      B3,
                      descendants=[C4, D5],
                      shaped=structure(unit(B3), replies=[unit(C4, parent=B3, count=1),
                                                          unit(D5, parent=C4, level=2)]))

    marker = opening_tag(body, 'class="subtree cut"')[0]
    assert 'href="https://test.local/statuses/4#status-4"' in marker
    assert "data-level" not in marker and "hx-get" not in marker
    assert 'title="1 more reply - open this post in the center"' in marker


async def test_an_ancestor_with_answers_off_the_path_links_to_its_thread(monkeypatch):
    body = await page(monkeypatch,
                      B3,
                      ancestors=[A1, A2],
                      shaped=structure(unit(B3, quote=A1), [unit(A1, A2, others=2)]))

    ancestors = body[body.index('<ul class="ancestors">'):body.index('<div class="focus"')]
    assert '<a class="subtree" href="https://test.local/statuses/1#status-1"' in ancestors
    assert ">+ 2</a>" in ancestors


async def test_the_center_quotes_the_earlier_part_of_the_thread_above_it_answers(monkeypatch):
    body = await page(monkeypatch,
                      B3,
                      ancestors=[A1, A2],
                      shaped=structure(unit(B3, quote=A1), [unit(A1, A2, others=0)]))

    assert body.index("post 2 by alice") < body.index('<div class="focus"') < body.index(
        '<p class="part-quote">Kleine Änderungen sind der Kern.</p>') < body.index("post 3 by bob")


async def test_an_ancestor_quotes_the_earlier_part_it_answers(monkeypatch):
    body = await page(monkeypatch,
                      C4,
                      ancestors=[A1, A2, B3],
                      shaped=structure(unit(C4), [unit(A1, A2, others=0), unit(B3, quote=A1, others=0)]))

    assert body.count('<p class="part-quote">') == 1
    assert body.index("post 2 by alice") < body.index('class="part-quote"') < body.index("post 3 by bob")


async def test_a_parent_that_is_not_loaded_is_a_bare_plus_to_the_original(monkeypatch):
    lonely = post("2", "bob", None, pleroma={"parent_visible": False})

    body = await page(monkeypatch, lonely)

    assert '<a class="subtree top" href="https://remote.example/notes/2"' in body
    assert ">+</a>" in body
    assert body.index('class="subtree top"') < body.index('<div class="focus"')


async def test_the_plus_on_top_asks_the_top_of_the_threads_above(monkeypatch):
    top = post("1", "alice", None, pleroma={"parent_visible": False})

    body = await page(monkeypatch, B3, ancestors=[top], shaped=structure(unit(B3), [unit(top, others=0)]))

    assert '<a class="subtree top" href="https://remote.example/notes/1"' in body


async def test_a_post_that_answers_nothing_has_no_plus_on_top(monkeypatch):
    body = await page(monkeypatch, post("1", "alice"))

    assert "subtree top" not in body


async def test_the_chosen_part_of_a_thread_is_marked_in_the_center(monkeypatch):
    third = post("6", "alice", "2")

    body = await page(monkeypatch, A2, descendants=[A1, third], shaped=structure(unit(A1, A2, third)))

    assert opening_tag(body, "thread-part entry selected") == ['<div class="thread-part entry selected">']
    assert opening_tag(body, 'id="status-1"')[0].startswith('<div class="thread-part entry"')
    assert '<ul class="ancestors">' not in body


async def test_the_page_opens_at_the_start_of_the_thread_in_the_center(monkeypatch):
    third = post("6", "alice", "2")

    body = await page(monkeypatch, third, descendants=[A1, A2], shaped=structure(unit(A1, A2, third)))

    assert opening_tag(body, 'id="status-6"') == ['<div class="focus" id="status-6" data-unit="1">']
    assert body.index('id="status-6"') < body.index("Kleine Änderungen")


async def test_the_page_opens_at_a_single_post_in_the_center(monkeypatch):
    body = await page(monkeypatch, B3, ancestors=[A1], shaped=structure(unit(B3), [unit(A1, others=0)]))

    assert opening_tag(body, 'id="status-3"') == ['<div class="focus" id="status-3" data-unit="3">']


async def test_a_reply_to_an_earlier_part_quotes_the_part(monkeypatch):
    body = await page(monkeypatch,
                      A1,
                      descendants=[A2, B3],
                      shaped=structure(unit(A1, A2), replies=[unit(B3, parent=A1, quote=A1)]))

    assert body.count('<p class="part-quote">Kleine Änderungen sind der Kern.</p>') == 1
    assert body.index("post 2 by alice") < body.index('class="part-quote"') < body.index("post 3 by bob")


async def test_a_boost_puts_the_shared_post_in_the_center(monkeypatch):
    shared = post("7", "carol")
    _login(monkeypatch)
    context = {"ancestors": [], "descendants": [], "profed": structure(unit(shared))}
    client = Mock(get=AsyncMock(side_effect=lambda path, token: _resp(200,
                                                                      context
                                                                      if "/context" in path else
                                                                      {**post("9", "bob"), "reblog": shared})))
    monkeypatch.setattr(statuses, "api_client", lambda: client)

    body = (await _fetch(_app(monkeypatch), "/statuses/9")).text

    assert client.get.await_args_list[1] == call("/api/v1/statuses/7/context?profed_levels=5", token="tok")
    assert "post 7 by carol" in body


async def subtree(monkeypatch, cookie, level, shaped, descendants):
    _login(monkeypatch)
    client = api(C4, descendants=descendants, shaped=shaped)
    monkeypatch.setattr(statuses, "api_client", lambda: client)
    transport = httpx.ASGITransport(app=_app(monkeypatch))
    async with httpx.AsyncClient(transport=transport,
                                 base_url="https://test.local",
                                 cookies={"profed_tree_levels": cookie}) as browser:
        response = await browser.get(f"/statuses/4/subtree?level={level}")
    return client, response.text


async def test_a_subtree_loads_as_many_levels_as_the_cookie_leaves_room_for(monkeypatch):
    client, _ = await subtree(monkeypatch, "5", 2, structure(unit(C4)), [])

    assert client.get.await_args_list[1].args[0] == "/api/v1/statuses/4/context?profed_levels=3&profed_after="


async def test_a_subtree_loads_at_least_one_level(monkeypatch):
    client, _ = await subtree(monkeypatch, "2", 3, structure(unit(C4)), [])

    assert client.get.await_args_list[1].args[0] == "/api/v1/statuses/4/context?profed_levels=1&profed_after="


async def test_a_subtree_continues_the_levels_of_the_page(monkeypatch):
    six = post("6", "frank", "5")
    _, body = await subtree(monkeypatch,
                            "4",
                            2,
                            structure(unit(C4), replies=[unit(D5, parent=C4, count=1), unit(six, parent=D5, level=2)]),
                            [D5, six])

    assert body.lstrip().startswith('<ul class="tree-replies" id="replies-4" data-depth="3">')
    assert '<ul class="tree-replies" id="replies-5" data-depth="4">' in body
    assert body.index("post 5 by dora") < body.index("post 6 by frank")


async def test_a_subtree_brings_its_own_count_for_narrower_screens(monkeypatch):
    six = post("6", "frank", "5")
    _, body = await subtree(monkeypatch,
                            "4",
                            2,
                            structure(unit(C4), replies=[unit(D5, parent=C4, count=1), unit(six, parent=D5, level=2)]),
                            [D5, six])

    assert opening_tag(body, 'class="subtree cut"')[-1].startswith(
        '<a class="subtree cut" href="https://test.local/statuses/4#status-4"')
    assert body.rstrip().endswith(">+ 2</a>")


async def test_a_subtree_larger_than_a_page_ends_with_what_is_left(monkeypatch):
    shaped = structure(unit(C4), replies=[unit(D5, parent=C4, count=1)], cursor="NEXT", count=7)

    _, body = await subtree(monkeypatch, "3", 2, shaped, [D5])

    rest = body[body.index('<li class="tree-rest">'):body.rindex("</ul>")]
    assert '<a class="subtree" href="https://test.local/statuses/4#status-4"' in rest
    assert ">+ 5</a>" in rest


async def test_a_subtree_within_one_page_ends_without_a_rest(monkeypatch):
    _, body = await subtree(monkeypatch, "3", 2, structure(unit(C4), replies=[unit(D5, parent=C4)]), [D5])

    assert "tree-rest" not in body


async def test_a_subtree_marks_what_lies_deeper_still_for_loading(monkeypatch):
    _, body = await subtree(monkeypatch, "3", 2, structure(unit(C4), replies=[unit(D5, parent=C4, count=4)]), [D5])

    assert 'data-level="3" hx-get="/statuses/5/subtree?level=3"' in body


def test_the_width_rule_sets_the_levels_and_hides_what_does_not_fit_in_one_place():
    css = style_css().read_text(encoding="utf-8")
    queries = re.findall(r"@container column \(max-width: (\d+)px\) \{(.*?)\n\}", css, re.DOTALL)

    assert "main.column { container: column / inline-size; }" in css
    assert "main.column > * { --tree-levels: 5; }" in css
    assert [width for width, _ in queries] == ["960", "760", "560"]
    for (width, rules), levels in zip(queries, (4, 3, 2)):
        assert f"main.column > * {{ --tree-levels: {levels}; }}" in rules
        assert f'.tree-replies[data-depth="{levels + 1}"] {{ display: none; }}' in rules
        assert f'.tree-replies[data-depth="{levels + 1}"] ~ .subtree.cut {{ display: inline-flex; }}' in rules


def erik_reply():
    return post("6", "erik", "3", text="Ich sehe das anders.")


def arriving(monkeypatch, found=None, ancestors=(), shaped=None):
    def context():
        return {"ancestors": list(ancestors),
                "descendants": [],
                "profed": shaped or (structure(unit(found)) if found else None)}

    def answer(path, token):
        return (_resp(200, {"statuses": [found]} if found else {}) if path.startswith("/api/v2/search") else
                _resp(200, context()) if "/context" in path else
                _resp(200, found))

    client = Mock(get=AsyncMock(side_effect=answer))
    _login(monkeypatch)
    monkeypatch.setattr(statuses, "api_client", lambda: client)
    return client


async def arrival(monkeypatch, query, **world):
    client = arriving(monkeypatch, **world)
    transport = httpx.ASGITransport(app=_app(monkeypatch))
    async with httpx.AsyncClient(transport=transport, base_url="https://test.local") as browser:
        return await browser.get(f"/arrival?{query}"), client


def flat(tags):
    return [" ".join(tag.split()) for tag in tags]


def listed():
    return "holder=3&place=tree&listed=1&selected="


def unlisted():
    return "holder=1&place=ancestor&listed=0&selected="


async def test_a_reply_that_has_not_arrived_yet_is_asked_for_again_shortly(monkeypatch):
    response, client = await arrival(monkeypatch, f"uri={erik_reply()['uri']}&{listed()}&attempt=0")

    assert client.get.await_args_list[0].args[0] == ("/api/v2/search?q=https%3A%2F%2Fremote.example%2Fnotes%2F6"
                                                     "&type=statuses")
    assert flat(opening_tag(response.text, "hx-get")) == [
        '<li class="tree-node reply-pending" data-posted data-holder="3" '
        'hx-get="/arrival?uri=https%3A%2F%2Fremote.example%2Fnotes%2F6'
        '&amp;holder=3&amp;place=tree&amp;listed=1&amp;selected=&amp;attempt=1" '
        'hx-trigger="load delay:250ms" hx-swap="outerHTML">']
    assert "Sending your reply" in response.text


async def test_a_reply_without_a_place_in_the_tree_waits_unseen(monkeypatch):
    response, _ = await arrival(monkeypatch, f"uri={erik_reply()['uri']}&{unlisted()}&attempt=0")

    assert flat(opening_tag(response.text, "hx-get"))[0].startswith('<div class="reply-pending" data-posted '
                                                                    'data-holder="1" hidden ')
    assert "Sending your reply" not in response.text


async def test_the_next_ask_keeps_where_the_reply_belongs_and_which_part_was_chosen(monkeypatch):
    response, _ = await arrival(monkeypatch,
                                f"uri={erik_reply()['uri']}&holder=1&place=ancestor&listed=0&selected=2&attempt=3")

    assert "&amp;holder=1&amp;place=ancestor&amp;listed=0&amp;selected=2&amp;attempt=4" in response.text


async def test_the_wait_for_a_reply_grows_up_to_four_seconds(monkeypatch):
    response, _ = await arrival(monkeypatch, f"uri={erik_reply()['uri']}&{listed()}&attempt=7")

    assert 'hx-trigger="load delay:4000ms"' in response.text


async def test_a_reply_that_never_arrives_leaves_a_note_where_it_belongs_and_stops_asking(monkeypatch):
    response, _ = await arrival(monkeypatch, f"uri={erik_reply()['uri']}&{listed()}&attempt=8")

    assert "hx-get" not in response.text
    assert "Reload the page to see it here." in response.text


async def test_a_reply_without_a_place_that_never_arrives_leaves_nothing(monkeypatch):
    response, _ = await arrival(monkeypatch, f"uri={erik_reply()['uri']}&{unlisted()}&attempt=8")

    assert response.text.strip() == ""


async def test_an_arrived_reply_takes_its_place_in_the_tree(monkeypatch):
    response, client = await arrival(monkeypatch,
                                     f"uri={erik_reply()['uri']}&{listed()}&attempt=2",
                                     found=erik_reply(),
                                     ancestors=[B3],
                                     shaped=structure(unit(erik_reply()), [unit(B3, others=0)]))

    assert client.get.await_args_list[-1].args[0] == "/api/v1/statuses/6/context?profed_levels=1"
    assert opening_tag(response.text, "tree-node") == ['<li class="tree-node" data-unit="6" data-posted>']
    assert 'id="status-6"' in response.text
    assert "Ich sehe das anders." in response.text
    assert response.headers["Profed-Arrived"] == "unit"


async def test_an_arrived_reply_without_a_place_only_counts(monkeypatch):
    response, _ = await arrival(monkeypatch,
                                f"uri={erik_reply()['uri']}&{unlisted()}&attempt=2",
                                found=erik_reply(),
                                ancestors=[B3],
                                shaped=structure(unit(erik_reply()), [unit(B3, others=0)]))

    assert response.text.strip() == ""
    assert response.headers["Profed-Arrived"] == "unit"


async def test_an_arrived_reply_to_an_earlier_part_quotes_that_part(monkeypatch):
    reply = post("6", "erik", "1", text="Zum ersten Teil.")
    response, _ = await arrival(monkeypatch,
                                f"uri={reply['uri']}&{listed()}&attempt=0",
                                found=reply,
                                ancestors=[A1, A2],
                                shaped=structure(unit(reply, quote=A1), [unit(A1, A2, others=0)]))

    assert '<p class="part-quote">' in response.text


async def test_an_arrived_continuation_joins_its_thread_where_it_stands(monkeypatch):
    third = post("6", "alice", "2", text="Und noch etwas.")
    response, _ = await arrival(monkeypatch,
                                f"uri={third['uri']}&{listed()}&attempt=0",
                                found=third,
                                ancestors=[A1, A2],
                                shaped=structure(unit(A1, A2, third)))

    assert opening_tag(response.text, "hx-swap-oob") == [
        '<article class="h-entry status entry thread multipart" '
        'hx-swap-oob="outerHTML:[data-unit=&#39;1&#39;] &gt; article">']
    assert "Und noch etwas." in response.text
    assert "tree-node" not in response.text
    assert response.headers["Profed-Arrived"] == "part"


async def test_an_arrived_continuation_keeps_the_quote_of_its_thread(monkeypatch):
    more = post("6", "bob", "3", text="Und noch etwas.")
    response, _ = await arrival(monkeypatch,
                                f"uri={more['uri']}&{listed()}&attempt=0",
                                found=more,
                                ancestors=[A1, A2, B3],
                                shaped=structure(unit(B3, more, quote=A1), [unit(A1, A2, others=0)]))

    assert response.headers["Profed-Arrived"] == "part"
    assert '<p class="part-quote">' in response.text


async def test_an_arrived_continuation_of_the_center_keeps_the_chosen_part_marked(monkeypatch):
    third = post("6", "alice", "2", text="Und noch etwas.")
    response, _ = await arrival(monkeypatch,
                                f"uri={third['uri']}&holder=1&place=focus&listed=1&selected=2&attempt=0",
                                found=third,
                                ancestors=[A1, A2],
                                shaped=structure(unit(A1, A2, third)))

    assert opening_tag(response.text, "thread-part entry selected") == ['<div class="thread-part entry selected">']


async def test_an_arrived_continuation_of_an_ancestor_only_counts_beside_the_path(monkeypatch):
    third = post("6", "alice", "2", text="Und noch etwas.")
    response, _ = await arrival(monkeypatch,
                                f"uri={third['uri']}&{unlisted()}&attempt=0",
                                found=third,
                                ancestors=[A1, A2],
                                shaped=structure(unit(A1, A2, third)))

    assert response.text.strip() == ""
    assert response.headers["Profed-Arrived"] == "unit"


async def test_the_center_and_every_reply_name_the_unit_they_hold(monkeypatch):
    body = await page(monkeypatch,
                      A2,
                      descendants=[A1, B3],
                      shaped=structure(unit(A1, A2), replies=[unit(B3, parent=A1)]))

    assert opening_tag(body, 'class="focus"') == ['<div class="focus" id="status-2" data-unit="1">']
    assert opening_tag(body, "tree-node") == ['<li class="tree-node" data-unit="3">']


async def test_every_ancestor_names_the_unit_it_holds(monkeypatch):
    body = await page(monkeypatch, B3, ancestors=[A1, A2], shaped=structure(unit(B3), [unit(A1, A2, others=0)]))

    assert opening_tag(body, 'class="ancestor"') == ['<li class="ancestor" data-unit="1">']


def declarations(selector):
    [found] = re.findall(r"^" + re.escape(selector) + r" \{([^}]*)\}",
                         style_css().read_text(encoding="utf-8"),
                         re.MULTILINE)
    return {name.strip(): value.strip()
            for name, value in (item.split(":", 1) for item in found.split(";") if item.strip())}


def test_a_thread_in_the_discussion_takes_no_level_of_its_own():
    flat = {"margin-left": "0", "padding-left": "0", "border-left": "0"}

    assert declarations(".discussion .thread.multipart .thread-body") == flat


def test_the_chosen_part_is_marked_at_the_edge_of_the_center():
    inset = declarations(".focus")["padding"].split()[1]

    assert declarations(".focus .thread-part.selected") == {"margin-left": f"-{inset}",
                                                            "padding-left": f"calc({inset} - 3px)",
                                                            "border-left": "3px solid var(--accent)"}


def test_a_header_wraps_instead_of_running_over():
    css = style_css().read_text(encoding="utf-8")

    assert re.findall(r"^\.status-head \{([^}]*)\}", css, re.MULTILINE)[0].count("flex-wrap: wrap") == 1

