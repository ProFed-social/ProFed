# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from types import SimpleNamespace

import httpx
import pytest
from starlette.datastructures import FormData

from profed.components.client import pictures
from profed.models.mastodon import placeholder_avatar

from _fakes.uploads import uploaded


@pytest.fixture
def clock(monkeypatch):
    now = SimpleNamespace(seconds=1000)
    monkeypatch.setattr(pictures, "time", SimpleNamespace(time=lambda: now.seconds))
    return now


def answer(status_code, **kwargs):
    return httpx.Response(status_code, request=httpx.Request("GET", "https://test.local/api"), **kwargs)


def form(**fields):
    return FormData(list(fields.items()))


def member(**more):
    return {"username": "alice", "token": "tok", "avatar": "old", **more}


def account(**pictured):
    return {"display_name": "Alice", "avatar": None, "header": None, **pictured}


@pytest.mark.parametrize("fields, expected", [({}, {}),
                                              ({"avatar": uploaded(b"")}, {}),
                                              ({"avatar": "text"}, {}),
                                              ({"profed_remove_avatar": ""}, {}),
                                              ({"avatar": uploaded(b"x")}, {"avatar": True}),
                                              ({"profed_remove_header": "true"}, {"header": False}),
                                              ({"avatar": uploaded(b"x"), "profed_remove_avatar": "true"},
                                               {"avatar": True})],
                         ids=("nothing", "empty", "text", "not removed", "file", "removed", "both"))
def test_a_form_says_which_pictures_change(fields, expected):
    assert pictures.changed(form(**fields)) == expected


async def test_a_picture_goes_along_with_its_settings():
    sent = await pictures.with_pictures(form(avatar=uploaded(b"data", "me.jpg"),
                                             profed_avatar_crop="1,2,3",
                                             profed_avatar_keep_private="true",
                                             profed_remove_avatar="",
                                             profed_header_crop="4,5,6",
                                             profed_remove_header="true"),
                                        {"note": "Hi"})

    assert sent == {"data": {"note": "Hi",
                             "profed_avatar_crop": "1,2,3",
                             "profed_avatar_keep_private": "true",
                             "profed_header_crop": "4,5,6",
                             "profed_remove_header": "true"},
                    "files": {"avatar": ("me.jpg", b"data", "image/jpeg")}}


async def test_without_a_change_only_the_text_is_sent():
    assert await pictures.with_pictures(form(profed_avatar_crop="1,2,3"), {"note": "Hi"}) == {"data": {"note": "Hi"}}


@pytest.mark.parametrize("response, words", [
    (answer(422, json={"detail": "unsupported_media_type"}), "JPEG, PNG, WebP or GIF"),
    (answer(422, json={"detail": "file_too_large"}), "too large"),
    (answer(422, json={"detail": "invalid_image"}), "could not be read"),
    (answer(422, json={"detail": "invalid_crop"}), "part")],
    ids=("type", "size", "image", "crop"))
def test_a_refused_picture_is_explained(response, words):
    assert words in (pictures.problem(response) or "")


@pytest.mark.parametrize("response", (answer(422, json={"detail": "invalid_resume"}),
                                      answer(422, json={"detail": [{"loc": ["body"]}]}),
                                      answer(502, text="gone")),
                         ids=("resume", "list", "gateway"))
def test_other_problems_are_not_about_pictures(response):
    assert pictures.problem(response) is None


async def test_the_limit_comes_from_the_instance():
    async def stated(path):
        return answer(200, json={"configuration": {"media_attachments": {"image_size_limit": 7}}})

    async def silent(path):
        return answer(503)

    assert [await pictures.size_limit(SimpleNamespace(get=get)) for get in (stated, silent)] == [7, None]


def test_a_new_avatar_is_known_at_once(clock):
    session = pictures.after_saving(member(), form(avatar=uploaded(b"x"), shown_avatar="old"), account(avatar="new"))

    assert (session["avatar"], session["display_name"], session["token"]) == ("new", "Alice", "tok")
    assert pictures.is_scaling(session)


def test_a_server_that_still_tells_the_older_picture_is_corrected(clock):
    session = pictures.after_saving(member(),
                                    form(avatar=uploaded(b"x"), shown_avatar="old"),
                                    account(avatar="new", header="banner"))

    assert [pictures.current(session, account(avatar=stated, header="banner"))["avatar"]
            for stated in ("old", "new", "scaled")] == ["new", "new", "scaled"]
    assert pictures.current(session, account(avatar="old", header="banner"))["header"] == "banner"


def test_a_first_picture_replaces_none(clock):
    session = pictures.after_saving(member(avatar=None),
                                    form(header=uploaded(b"x"), shown_header=""),
                                    account(header="new"))

    assert pictures.current(session, account(header=None))["header"] == "new"
    assert not pictures.is_scaling(session)


def test_a_later_save_without_a_picture_keeps_the_new_one(clock):
    first = pictures.after_saving(member(), form(avatar=uploaded(b"x"), shown_avatar="old"), account(avatar="new"))
    second = pictures.after_saving(first, form(shown_avatar="new"), account(avatar="old"))

    assert second["avatar"] == "new"
    assert pictures.current(second, account(avatar="old"))["avatar"] == "new"


def test_a_new_banner_does_not_make_the_new_avatar_forgotten(clock):
    first = pictures.after_saving(member(), form(avatar=uploaded(b"x"), shown_avatar="old"), account(avatar="new"))
    second = pictures.after_saving(first, form(header=uploaded(b"y")), account(avatar="old", header="banner"))

    assert pictures.current(second, account(avatar="old"))["avatar"] == second["avatar"] == "new"
    assert pictures.is_scaling(second)


def test_a_second_picture_outdates_both_before(clock):
    first = pictures.after_saving(member(), form(avatar=uploaded(b"x"), shown_avatar="old"), account(avatar="new"))
    second = pictures.after_saving(first, form(avatar=uploaded(b"y"), shown_avatar="new"), account(avatar="newer"))

    assert {pictures.current(second, account(avatar=stated))["avatar"] for stated in ("old", "new")} == {"newer"}


def test_a_removed_picture_stays_away_and_is_not_waited_for(clock):
    session = pictures.after_saving(member(),
                                    form(profed_remove_avatar="true", shown_avatar="old"),
                                    account(avatar=placeholder_avatar()))

    assert pictures.current(session, account(avatar="old"))["avatar"] == placeholder_avatar()
    assert not pictures.is_scaling(session)


def test_after_a_while_the_server_is_believed_again(clock):
    session = pictures.after_saving(member(), form(avatar=uploaded(b"x"), shown_avatar="old"), account(avatar="new"))
    clock.seconds += pictures.patience() + 1

    assert pictures.current(session, account(avatar="old"))["avatar"] == "old"
    assert not pictures.is_scaling(session)


def test_an_older_change_does_not_live_on_with_a_new_one(clock):
    first = pictures.after_saving(member(), form(avatar=uploaded(b"x"), shown_avatar="old"), account(avatar="new"))
    clock.seconds += pictures.patience() + 1
    second = pictures.after_saving(first, form(header=uploaded(b"y")), account(avatar="new", header="banner"))

    assert not pictures.is_scaling(second)
    assert pictures.current(second, account(avatar="old"))["avatar"] == "old"


@pytest.mark.parametrize("stated", (None, "old", "new"))
def test_an_avatar_that_is_not_scaled_yet_changes_nothing(clock, stated):
    session = pictures.after_saving(member(), form(avatar=uploaded(b"x"), shown_avatar="old"), account(avatar="new"))

    assert pictures.after_scaling(session, stated) is session


def test_the_scaled_avatar_ends_the_waiting(clock):
    session = pictures.after_saving(member(), form(avatar=uploaded(b"x"), shown_avatar="old"), account(avatar="new"))
    scaled = pictures.after_scaling(session, "scaled")

    assert (scaled["avatar"], pictures.is_scaling(scaled)) == ("scaled", False)
    assert pictures.current(scaled, account(avatar="old"))["avatar"] == "new"


def test_a_new_account_waits_for_the_scaled_avatar_if_it_has_one(clock):
    assert [pictures.is_scaling(pictures.after_creating(member(), account(avatar=avatar)))
            for avatar in ("https://example.com/me.jpg", placeholder_avatar(), None)] == [True, False, False]

