# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime, timezone
from unittest.mock import AsyncMock, Mock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from profed.components.api.c2s import friendica
from profed.components.api.c2s.friendica.photos import router as photos_module
from profed.components.api.c2s.shared.auth import current_user


def alice() -> dict:
    return {"preferred_username": "alice", "sub": "alice"}


def acting() -> dict:
    return {"preferred_username": "o1", "sub": "o1", "person": "alice", "organization": "o1"}


def moment() -> datetime:
    return datetime(2026, 12, 30, 10, 5, 7, tzinfo=timezone.utc)


def post() -> dict:
    return {"id": "9", "url": "https://example.com/notes/1", "visibility": "public", "created_at": "2026-12-30"}


def picture(file_id: str = "abc", **fields) -> dict:
    return {"file_id": file_id,
            "url": f"https://fake.example.com/{file_id}",
            "content_type": "image/png",
            "size": 5,
            "filename": "chart.png",
            "description": "A chart",
            "width": 4,
            "height": 3,
            "variants": ["preview"],
            "uploaded_at": moment(),
            "posts": [],
            "in_profile": False,
            "free": True,
            "unused": False,
            **fields}


def store(*pictures, **answers) -> Mock:
    return Mock(pictures=AsyncMock(return_value=list(pictures)),
                **{name: AsyncMock(return_value=answer) for name, answer in answers.items()})


@pytest.fixture
def ask(fake_bus, fake_media_storage):
    def asked(method: str, path: str, stored=None, *, found=None, claims=None, **sent):
        app = FastAPI()
        friendica.mount_routers(app, [])
        app.dependency_overrides[current_user] = lambda: claims or alice()

        with patch.object(photos_module, "owner_of", AsyncMock(return_value="alice")), \
             patch.object(photos_module, "owned_file", AsyncMock(return_value=found)), \
             patch.object(photos_module.storage, "storage", AsyncMock(return_value=stored)):
            return TestClient(app).request(method, f"/friendica{path}", **sent)

    return asked


def refusal(message: str) -> tuple[int, dict]:
    return 400, {"detail": message}


def deleted(bus) -> list[tuple[str, dict]]:
    return [(event["object_id"], event["payload"])
            for event in bus.topic("media").published
            if event["event_type"] == "deleted"]


@pytest.mark.parametrize("ending", ["", ".json"])
def test_the_albums_follow_from_where_pictures_are_used(ask, ending):
    groups = [{"in_profile": False, "unused": True, "files": 216, "since": moment()},
              {"in_profile": True, "unused": False, "files": 2, "since": moment()},
              {"in_profile": False, "unused": False, "files": 14, "since": moment()}]
    stored = store(picture_groups=groups)

    assert ask("GET", f"/photoalbums{ending}", stored).json() == \
           [{"name": "Wall Photos", "created": "2026-12-30 10:05:07", "count": 14},
            {"name": "Profile Photos", "created": "2026-12-30 10:05:07", "count": 2},
            {"name": "Unused", "created": "2026-12-30 10:05:07", "count": 216}]
    stored.picture_groups.assert_awaited_once_with("alice")


def test_an_album_without_pictures_is_not_there(ask):
    stored = store(picture_groups=[{"in_profile": True, "unused": False, "files": 2, "since": moment()}])

    assert [album["name"] for album in ask("GET", "/photoalbums", stored).json()] == ["Profile Photos"]


@pytest.mark.parametrize("name, in_profile, unused",
                         [("Wall Photos", False, False), ("Profile Photos", True, False), ("Unused", False, True)])
def test_an_album_shows_its_pictures(ask, name, in_profile, unused):
    stored = store(picture(in_profile=in_profile, unused=unused))
    [shown] = ask("GET", "/photoalbum", stored, params={"album": name}).json()

    assert (shown["id"], shown["album"]) == ("abc", name)
    stored.pictures.assert_awaited_once_with("alice",
                                             in_profile=in_profile,
                                             unused=unused,
                                             newest_first=False,
                                             limit=50,
                                             offset=0)


@pytest.mark.parametrize("asked, given", [({"limit": 10, "offset": 20, "latest_first": "true"}, (True, 10, 20)),
                                          ({"limit": 9999, "offset": -1}, (False, 500, 0)),
                                          ({"limit": 0}, (False, 1, 0))])
def test_an_album_comes_in_pages(ask, asked, given):
    stored = store()
    ask("GET", "/photoalbum", stored, params={"album": "Unused", **asked})
    sent = stored.pictures.await_args.kwargs

    assert (sent["newest_first"], sent["limit"], sent["offset"]) == given


def test_an_album_nobody_knows_is_empty(ask):
    assert ask("GET", "/photoalbum", store(picture()), params={"album": "Holidays"}).json() == []


def test_an_album_needs_a_name(ask):
    response = ask("GET", "/photoalbum", store())

    assert (response.status_code, response.json()) == refusal("no album name specified")


def test_all_pictures_are_listed_with_what_the_apps_need(ask):
    stored = store(picture(posts=[post()]))

    assert ask("GET", "/photos/list", stored).json() == \
           [{"id": "abc",
             "media-id": "abc",
             "created": "2026-12-30 10:05:07",
             "edited": "2026-12-30 10:05:07",
             "title": "",
             "desc": "A chart",
             "album": "Wall Photos",
             "filename": "chart.png",
             "type": "image/png",
             "width": 4,
             "height": 3,
             "datasize": 5,
             "profile": 0,
             "allow_cid": "",
             "deny_cid": "",
             "allow_gid": "",
             "deny_gid": "",
             "scale": 0,
             "scales": [{"id": "abc",
                         "scale": 0,
                         "link": "https://fake.example.com/abc",
                         "width": 4,
                         "height": 3,
                         "size": 5}],
             "thumb": "https://fake.example.com/abc_preview",
             "profed": {"posts": [post()], "in_profile": False, "unused": False}}]
    stored.pictures.assert_awaited_once_with("alice")


def test_what_is_not_known_about_a_picture_is_empty_and_not_missing(ask):
    unknown = picture(description=None, filename=None, width=None, height=None, variants=[], in_profile=True)
    [shown] = ask("GET", "/photos/list", store(unknown)).json()

    assert (shown["desc"], shown["filename"], shown["width"], shown["height"], shown["profile"], shown["thumb"]) == \
           ("", "", 0, 0, 1, "https://fake.example.com/abc")
    assert (shown["scales"][0]["width"], shown["scales"][0]["height"]) == (0, 0)


def test_a_picture_of_the_profile_is_marked_with_a_number(ask):
    assert '"profile":1,' in ask("GET", "/photos/list", store(picture(in_profile=True))).text


def test_a_single_picture_has_links_instead_of_a_thumb(ask):
    shown = ask("GET", "/photo", found=picture(), params={"photo_id": "abc"}).json()

    assert shown["link"] == ["https://fake.example.com/abc", "https://fake.example.com/abc_preview"]
    assert (shown["friendica_activities"], shown["friendica_comments"], shown["rights_mismatch"]) == ([], [], False)
    assert "thumb" not in shown


@pytest.mark.parametrize("found", [None, picture(content_type="video/mp4")])
def test_only_pictures_can_be_asked_for(ask, found):
    assert ask("GET", "/photo", found=found, params={"photo_id": "abc"}).status_code == 404


def test_a_picture_needs_a_name_to_be_found(ask):
    response = ask("GET", "/photo")

    assert (response.status_code, response.json()) == refusal("no photo_id specified")


@pytest.mark.parametrize("claims, person", [(alice(), {}), (acting(), {"person": "alice"})])
def test_an_uploaded_picture_comes_back_as_it_is_listed(ask, claims, person):
    with patch.object(photos_module, "process_upload", AsyncMock(return_value=Mock(id="abc"))) as upload:
        response = ask("POST",
                       "/photo/create",
                       store(file=picture()),
                       claims=claims,
                       data={"album": "Holidays", "desc": "A chart", "allow_cid": ""},
                       files={"media": ("image.jpeg", b"jpeg", "image/*")})

    [called] = upload.await_args_list
    username, media, description = called.args
    assert (response.status_code, response.json()["id"], response.json()["album"]) == (200, "abc", "Wall Photos")
    assert (username, media.filename, description, called.kwargs) == \
           (claims["preferred_username"], "image.jpeg", "A chart", person)


@pytest.mark.parametrize("sent, message",
                         [({"data": {"album": "Wall Photos"}}, "no media data submitted"),
                          ({"json": {"media": "cGljdHVyZQ=="}}, "no media data submitted"),
                          ({"files": {"media": ("film.mp4", b"film", "video/mp4")}},
                           "only pictures belong into an album")])
def test_without_a_picture_nothing_is_uploaded(ask, sent, message):
    with patch.object(photos_module, "process_upload", AsyncMock()) as upload:
        response = ask("POST", "/photo/create", store(), **sent)

    assert (response.status_code, response.json()) == refusal(message)
    upload.assert_not_awaited()


@pytest.mark.parametrize("sent", [{"json": {"photo_id": "abc", "album": "Unused", "desc": "Bars"}},
                                  {"data": {"photo_id": "abc", "album": "x", "album_new": "x", "desc": "Bars"}},
                                  {"data": {"photo_id": "abc", "album_new": "Wall Photos", "desc": "Bars"}},
                                  {"files": {"photo_id": (None, "abc"), "desc": (None, "Bars")}},
                                  {"data": {"photo_id": "abc", "album_new": "", "desc": "Bars"}}])
def test_the_description_of_a_picture_can_be_changed(ask, sent):
    with patch.object(photos_module, "described", AsyncMock()) as described:
        response = ask("POST", "/photo/update", found=picture(), **sent)

    assert response.json() == {"result": "updated", "message": "Image id `abc` has been updated."}
    described.assert_awaited_once_with(picture(), "Bars", alice())


def test_an_empty_description_is_a_change(ask):
    with patch.object(photos_module, "described", AsyncMock()) as described:
        ask("POST", "/photo/update", found=picture(), data={"photo_id": "abc", "desc": ""})

    described.assert_awaited_once_with(picture(), "", alice())


def test_without_a_change_nothing_happens(ask):
    with patch.object(photos_module, "described", AsyncMock()) as described:
        response = ask("POST", "/photo/update", found=picture(), data={"photo_id": "abc", "album": "Unused"})

    assert response.json() == {"result": "cancelled", "message": "Nothing to update for image id `abc`."}
    described.assert_not_awaited()


@pytest.mark.parametrize("sent, message",
                         [({"data": {"album": "Unused", "album_new": "Holidays"}},
                           "albums follow from where a picture is used, it cannot be moved"),
                          ({"files": {"media": ("image.png", b"png", "image/png")}}, "a picture cannot be replaced")])
def test_a_picture_is_neither_moved_nor_replaced(ask, sent, message):
    with patch.object(photos_module, "described", AsyncMock()) as described:
        response = ask("POST", "/photo/update", found=picture(), params={"photo_id": "abc", "desc": "Bars"}, **sent)

    assert (response.status_code, response.json()) == refusal(message)
    described.assert_not_awaited()


@pytest.mark.parametrize("path", ["/photo/update", "/photo/delete"])
@pytest.mark.parametrize("sent, found, message",
                         [({}, picture(), "no photo_id specified"),
                          ({"data": {"photo_id": "abc"}}, None, "photo not available"),
                          ({"data": {"photo_id": "abc"}}, picture(content_type="video/mp4"), "photo not available")])
def test_a_change_needs_a_picture_of_ones_own(ask, fake_bus, path, sent, found, message):
    response = ask("POST", path, found=found, **sent)

    assert (response.status_code, response.json()) == refusal(message)
    assert deleted(fake_bus) == []


@pytest.mark.parametrize("method, path, sent", [("POST", "/photo/delete?photo_id=abc", {"json": {}}),
                                                ("DELETE", "/photo/delete?photo_id=abc", {}),
                                                ("POST", "/photo/delete", {"files": {"photo_id": (None, "abc")}}),
                                                ("POST", "/photo/delete.json", {"data": {"photo_id": "abc"}})])
def test_a_picture_is_deleted_whichever_way_an_app_asks(ask, fake_bus, method, path, sent):
    response = ask(method, path, found=picture(), claims=acting(), **sent)

    assert response.json() == {"result": "deleted", "message": "photo with id `abc` has been deleted from server."}
    assert deleted(fake_bus) == [("abc", {"person": "alice"})]


def test_a_picture_in_use_stays(ask, fake_bus):
    response = ask("POST", "/photo/delete", found=picture(free=False), data={"photo_id": "abc"})

    assert (response.status_code, response.json()) == refusal("photo is still shown in a post or profile")
    assert deleted(fake_bus) == []


@pytest.mark.parametrize("method, sent", [("POST", {"data": {"album": "Unused"}}),
                                          ("DELETE", {"params": {"album": "Unused"}})])
def test_deleting_the_unused_album_deletes_what_is_unused(ask, fake_bus, method, sent):
    stored = store(picture("a", unused=True), picture("b", unused=True))
    response = ask(method, "/photoalbum/delete", stored, **sent)

    assert response.json() == {"result": "deleted",
                               "message": "album `Unused` with all containing photos has been deleted."}
    assert deleted(fake_bus) == [("a", {}), ("b", {})]
    stored.pictures.assert_awaited_once_with("alice", in_profile=False, unused=True)


@pytest.mark.parametrize("name, pictures, message",
                         [("Wall Photos", [picture()], "only the album `Unused` can be deleted"),
                          ("Profile Photos", [picture()], "only the album `Unused` can be deleted"),
                          ("Holidays", [picture()], "album not available"),
                          ("Unused", [], "album not available"),
                          ("", [picture()], "no albumname specified")])
def test_no_other_album_can_be_deleted(ask, fake_bus, name, pictures, message):
    response = ask("POST", "/photoalbum/delete", store(*pictures), data={"album": name})

    assert (response.status_code, response.json()) == refusal(message)
    assert deleted(fake_bus) == []


def test_an_album_cannot_be_renamed(ask):
    response = ask("POST", "/photoalbum/update", data={"album": "Unused", "album_new": "Holidays"})

    assert (response.status_code, response.json()) == \
           refusal("albums follow from where a picture is used and cannot be renamed")

