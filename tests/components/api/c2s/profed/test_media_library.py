# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime, timezone
from unittest.mock import AsyncMock, Mock, patch
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from profed.components.api.c2s.profed.media import router as media_module
from profed.components.api.c2s.shared.auth import current_user
from profed.components.api.c2s.shared.media.storage import Place


def moment(minute: int = 0) -> datetime:
    return datetime(2026, 12, 30, 10, minute, tzinfo=timezone.utc)


def post() -> dict:
    return {"id": "9", "url": "https://example.com/notes/1", "visibility": "public", "created_at": "2026-12-30"}


def file(**fields) -> dict:
    return {"file_id": "abc",
            "url": "https://fake.example.com/abc",
            "content_type": "image/png",
            "size": 5,
            "filename": "chart.png",
            "description": "A chart",
            "width": 4,
            "height": 3,
            "variants": [],
            "uploaded_at": moment(),
            "posts": [],
            "in_profile": False,
            "free": True,
            "unused": False,
            **fields}


def store(*rows, **answers) -> Mock:
    return Mock(files=AsyncMock(return_value=list(rows)),
                unused_files=AsyncMock(return_value=list(rows)),
                **{name: AsyncMock(return_value=answer) for name, answer in answers.items()})


@pytest.fixture
def client(fake_bus, fake_media_storage):
    app = FastAPI()
    app.include_router(media_module.router)
    app.dependency_overrides[current_user] = lambda: {"preferred_username": "alice", "sub": "alice"}

    with patch.object(media_module, "owner_of", AsyncMock(return_value="alice")):
        yield TestClient(app)


def asked(client, storage: Mock, method: str, path: str):
    with patch.object(media_module.storage, "storage", AsyncMock(return_value=storage)):
        return client.request(method, path)


def test_a_file_says_what_it_is_and_where_it_is_shown(client):
    [shown] = asked(client, store(file(posts=[post()], in_profile=True)), "GET", "/media").json()

    assert shown == {"id": "abc",
                     "type": "image",
                     "url": "https://fake.example.com/abc",
                     "preview_url": "https://fake.example.com/abc",
                     "mime_type": "image/png",
                     "filename": "chart.png",
                     "description": "A chart",
                     "meta": {"original": {"width": 4, "height": 3}},
                     "size": 5,
                     "created_at": "2026-12-30T10:00:00.000Z",
                     "posts": [post()],
                     "in_profile": True,
                     "unused": False}


@pytest.mark.parametrize("fields, kind, preview",
                         [({"variants": ["icon", "large", "preview"]}, "image", "abc_preview"),
                          ({"variants": ["large", "small"]}, "image", "abc_large"),
                          ({"variants": ["wide"]}, "image", "abc_wide"),
                          ({"content_type": "image/gif"}, "gifv", "abc"),
                          ({"content_type": "video/mp4"}, "video", "abc_small"),
                          ({"content_type": "video/mp4", "width": None}, "video", None),
                          ({"content_type": "audio/ogg", "width": None}, "audio", None),
                          ({"content_type": "application/pdf"}, "unknown", None)])
def test_the_smallest_fitting_picture_stands_for_a_file(client, fields, kind, preview):
    [shown] = asked(client, store(file(**fields)), "GET", "/media").json()

    assert (shown["type"], shown["preview_url"]) == (kind, preview and f"https://fake.example.com/{preview}")


def test_a_file_without_measures_has_none(client):
    [shown] = asked(client, store(file(width=None, height=None)), "GET", "/media").json()

    assert shown["meta"] is None


@pytest.mark.parametrize("query, method", [("", "files"), ("?unused=false", "files"), ("?unused=true", "unused_files")])
def test_the_list_can_be_limited_to_what_is_unused(client, query, method):
    storage = store()
    asked(client, storage, "GET", f"/media{query}")

    getattr(storage, method).assert_awaited_once_with("alice", None, 40)


def test_the_next_page_begins_where_this_one_ends(client):
    storage = store(file(file_id="a", uploaded_at=moment(5)), file(file_id="b", uploaded_at=moment(3)))
    link = asked(client, storage, "GET", "/media?unused=true&limit=2").headers["Link"]
    following = next(part for part in link.split(", ") if 'rel="next"' in part).partition(">")[0].lstrip("<")

    assert parse_qs(urlparse(following).query)["unused"] == ["true"]

    asked(client, storage, "GET", f"/media?{urlparse(following).query}")

    assert storage.unused_files.await_args.args == ("alice", Place(moment(3), "b"), 2)


@pytest.mark.parametrize("cursor", ["77", "yesterday_abc", "2026-12-30_a_b", "_"])
def test_a_strange_cursor_is_refused(client, cursor):
    assert asked(client, store(), "GET", f"/media?max_id={cursor}").status_code == 422


@pytest.mark.parametrize("limit", [0, 81])
def test_a_page_has_a_reasonable_size(client, limit):
    assert asked(client, store(), "GET", f"/media?limit={limit}").status_code == 422


def test_the_totals_are_handed_on(client):
    totals = {"files": 3, "size": 30, "unused_files": 1, "unused_size": 10}
    storage = store(totals=totals)

    assert asked(client, storage, "GET", "/media/totals").json() == totals
    storage.totals.assert_awaited_once_with("alice")


def test_everything_unused_is_deleted_at_once(client, fake_bus):
    storage = store(all_unused=[{"file_id": "a", "size": 3}, {"file_id": "b", "size": 4}])

    assert asked(client, storage, "DELETE", "/media/unused").json() == {"files": 2, "size": 7}
    storage.all_unused.assert_awaited_once_with("alice")
    assert [(event["event_type"], event["object_id"]) for event in fake_bus.topic("media").published] == \
           [("deleted", "a"), ("deleted", "b")]


def test_nothing_unused_is_no_error(client, fake_bus):
    assert asked(client, store(all_unused=[]), "DELETE", "/media/unused").json() == {"files": 0, "size": 0}
    assert fake_bus.topic("media").published == []

