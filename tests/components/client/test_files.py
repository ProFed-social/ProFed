# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from functools import cache
from unittest.mock import AsyncMock, Mock

import httpx
import pytest
from bs4 import BeautifulSoup, Tag
from fastapi import FastAPI

from profed.components.client import auth, files, templating


@cache
def rendering():
    return templating.build_environment(templating.standard_templates(), None)


def file(**fields) -> dict:
    return {"id": "abc",
            "type": "image",
            "url": "https://example.com/media/ab/abc",
            "preview_url": "https://example.com/media/ab/abc_preview",
            "mime_type": "image/png",
            "filename": "chart.png",
            "description": "A chart",
            "meta": None,
            "size": 819641,
            "created_at": "2026-12-30T10:00:00.000Z",
            "posts": [],
            "in_profile": False,
            "unused": False,
            **fields}


def post(number: int = 1, **fields) -> dict:
    return {"id": str(number),
            "url": f"https://example.com/notes/{number}",
            "visibility": "public",
            "created_at": f"2026-12-{number:02}T10:00:00.000Z",
            **fields}


def answer(data, status: int = 200, following: str = "") -> Mock:
    return Mock(status_code=status,
                json=Mock(return_value=data),
                text="",
                headers={"Link": f'<https://test.local/api/profed/media?{following}>; rel="next"'} if following else {})


def totals(files: int = 3, size: int = 30, unused_files: int = 0, unused_size: int = 0) -> dict:
    return {"files": files, "size": size, "unused_files": unused_files, "unused_size": unused_size}


def api(found=(), counted=None, deleted=None, status: int = 200, following: str = "") -> Mock:
    async def get(path, **_):
        return answer(counted or totals()) if path.endswith("/totals") else answer(list(found), 200, following)

    return Mock(get=AsyncMock(side_effect=get), request=AsyncMock(return_value=answer(deleted or {}, status)))


async def asked(monkeypatch, client: Mock, method: str, path: str):
    monkeypatch.setattr(files, "environment", rendering)
    monkeypatch.setattr(files, "api_client", lambda: client)
    monkeypatch.setattr(templating, "domain", lambda: "test.local")
    monkeypatch.setattr(auth,
                        "current_user_optional",
                        AsyncMock(return_value={"username": "alice", "acct": "alice@test.local", "token": "tok"}))
    app = FastAPI()
    app.include_router(files.router)

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://test.local") as visitor:
        return await visitor.request(method, path)


async def page(monkeypatch, *found, path: str = "/files", **more) -> BeautifulSoup:
    return BeautifulSoup((await asked(monkeypatch, api(found, **more), "GET", path)).text, "html.parser")


def one(found: Tag, selector: str) -> Tag:
    [match] = found.select(selector)
    return match


def text_of(tag: Tag) -> str:
    return " ".join(tag.get_text().split())


@pytest.mark.parametrize("path, unused", [("/files", "false"), ("/files?unused=true", "true")])
async def test_the_page_asks_for_the_files_of_whoever_is_signed_in(monkeypatch, path, unused):
    client = api([file()])
    await asked(monkeypatch, client, "GET", path)

    assert [(call.args[0], call.kwargs.get("params"), call.kwargs["token"]) for call in client.get.await_args_list] == \
           [("/api/profed/media", f"limit=40&unused={unused}", "tok"), ("/api/profed/media/totals", None, "tok")]


async def test_the_chosen_filter_is_marked(monkeypatch):
    for path, name in (("/files", "All"), ("/files?unused=true", "Unused")):
        [current] = (await page(monkeypatch, file(), path=path)).select(".files-filter [aria-current]")

        assert current.get_text() == name


async def test_a_file_shows_its_picture_name_and_size(monkeypatch):
    [entry] = (await page(monkeypatch, file())).select(".file")

    assert one(entry, ".file-preview")["href"] == "https://example.com/media/ab/abc"
    assert [(img["src"], img["alt"]) for img in entry.select("img")] == \
           [("https://example.com/media/ab/abc_preview", "A chart")]
    assert text_of(one(entry, ".file-name")) == "chart.png"
    assert text_of(one(entry, ".file-size")).startswith("819.6 kB, ")


@pytest.mark.parametrize("kind, shown", [("audio", "Recording"), ("unknown", "Document"), ("video", "Video")])
async def test_a_file_without_a_picture_says_what_it_is(monkeypatch, kind, shown):
    [entry] = (await page(monkeypatch, file(type=kind, preview_url=None, filename=None))).select(".file")

    assert entry.select("img") == []
    assert (text_of(one(entry, ".file-preview")), text_of(one(entry, ".file-name"))) == (shown, shown)


@pytest.mark.parametrize("fields, places",
                         [({"unused": True}, "Unused"),
                          ({}, "Not used yet"),
                          ({"in_profile": True}, "Profile picture"),
                          ({"posts": [post(1)]}, "In post of 2026-12-01"),
                          ({"posts": [post(1, visibility="direct")]}, "In message of 2026-12-01"),
                          ({"posts": [post(1)], "in_profile": True}, "Profile picture, in post of 2026-12-01"),
                          ({"posts": [post(number) for number in range(1, 6)]},
                           "In post of 2026-12-01, post of 2026-12-02, post of 2026-12-03 and 2 more")])
async def test_a_file_says_where_it_is_shown(monkeypatch, fields, places):
    [entry] = (await page(monkeypatch, file(**fields))).select(".file")

    assert text_of(one(entry, ".file-places")) == places
    assert [link["href"] for link in entry.select(".file-places a")] == \
           [f"https://test.local/statuses/{shown['id']}" for shown in fields.get("posts", [])[:3]]


@pytest.mark.parametrize("fields, offered", [({}, True),
                                             ({"unused": True}, True),
                                             ({"in_profile": True}, False),
                                             ({"posts": [post()]}, False)])
async def test_only_what_nothing_shows_can_be_deleted(monkeypatch, fields, offered):
    [entry] = (await page(monkeypatch, file(**fields))).select(".file")

    assert [(button["hx-delete"], button["hx-target"], button["hx-swap"], button["hx-confirm"])
            for button in entry.select("button")] == \
           ([("/files/abc", "closest .file", "delete", "Delete chart.png? It cannot be restored.")] if offered else [])


async def test_everything_unused_can_be_deleted_at_once(monkeypatch):
    found = await page(monkeypatch, file(), counted=totals(300, 2_000_000, 216, 204_000_000))
    [button] = found.select(".files-totals button")

    assert text_of(one(found, ".files-totals p")) == "300 files, 2.0 MB. Unused: 216, 204.0 MB."
    assert (button["hx-delete"], button["hx-target"], button["hx-swap"]) == \
           ("/files/unused", "#files-notice", "innerHTML")
    assert "216 unused files" in button["hx-confirm"]
    assert one(found, "#files-notice")["role"] == "status"


async def test_a_single_unused_file_is_one_file(monkeypatch):
    found = await page(monkeypatch, file(), counted=totals(1, 30, 1, 30))

    assert "Delete 1 unused file?" in one(found, ".files-totals button")["hx-confirm"]


async def test_without_unused_files_there_is_nothing_to_delete_at_once(monkeypatch):
    found = await page(monkeypatch, file(), counted=totals(1, 30))

    assert text_of(one(found, ".files-totals p")) == "1 file, 30 Bytes."
    assert found.select(".files-totals button") == []


@pytest.mark.parametrize("path, words",
                         [("/files", "not uploaded anything"), ("/files?unused=true", "no unused files")])
async def test_an_empty_list_says_why(monkeypatch, path, words):
    found = await page(monkeypatch, path=path)

    assert words in one(found, ".files-empty").get_text() and found.select(".files-list") == []


async def test_a_deleted_file_leaves_the_list_and_the_totals_follow(monkeypatch):
    client = api()
    response = await asked(monkeypatch, client, "DELETE", "/files/abc")

    assert client.request.await_args.args == ("DELETE", "/api/v1/media/abc")
    assert client.request.await_args.kwargs["token"] == "tok"
    assert (response.text, response.headers["HX-Trigger"]) == ("", "files-changed")
    assert one(await page(monkeypatch), ".files-totals")["hx-trigger"] == "files-changed from:body delay:1s"


@pytest.mark.parametrize("path", ["/files/abc", "/files/unused"])
async def test_a_refusal_is_reported(monkeypatch, path):
    assert (await asked(monkeypatch, api(status=422), "DELETE", path)).status_code == 422


@pytest.mark.parametrize("number, size, words", [(216, 204_000_000, "Deleted 216 files, 204.0 MB."),
                                                 (1, 30, "Deleted 1 file, 30 Bytes.")])
async def test_deleting_everything_unused_says_how_much_it_was(monkeypatch, number, size, words):
    client = api(deleted={"files": number, "size": size})
    response = await asked(monkeypatch, client, "DELETE", "/files/unused")
    answered = BeautifulSoup(response.text, "html.parser")

    assert client.request.await_args.args == ("DELETE", "/api/profed/media/unused")
    assert text_of(one(answered, "p")) == words
    assert one(answered, "div")["hx-swap-oob"] == "delete:.file.unused"
    assert response.headers["HX-Trigger"] == "files-changed"


async def test_the_files_that_vanish_are_the_unused_ones(monkeypatch):
    found = await page(monkeypatch, file(id="a", unused=True), file(id="b"), file(id="c", posts=[post()]))

    assert [button["hx-delete"] for button in found.select(".file.unused button")] == ["/files/a"]


async def test_the_list_goes_on_where_the_page_ended(monkeypatch):
    [further] = (await page(monkeypatch, file(), following="max_id=2026-12-30T10%3A00_abc")).select(".more")

    assert (further["hx-get"], further["hx-trigger"], further["hx-swap"]) == \
           ("/files/more?following=max_id%3D2026-12-30T10%253A00_abc", "intersect once", "outerHTML")

    client = api([file()], following="max_id=2026-12-29T10%3A00_def")
    response = await asked(monkeypatch, client, "GET", str(further["hx-get"]))

    assert client.get.await_args.kwargs["params"] == "max_id=2026-12-30T10%3A00_abc"
    assert len(BeautifulSoup(response.text, "html.parser").select(".file")) == 1
    assert "max_id%3D2026-12-29T10%253A00_def" in response.text


async def test_after_the_last_page_nothing_more_is_announced(monkeypatch):
    response = await asked(monkeypatch, api([], following="max_id=x"), "GET", "/files/more?following=max_id%3Dy")

    assert response.text.strip() == ""


async def test_the_totals_can_be_asked_for_again(monkeypatch):
    response = await asked(monkeypatch, api(counted=totals(2, 20)), "GET", "/files/totals")

    assert "2 files, 20 Bytes." in response.text and "<html" not in response.text

