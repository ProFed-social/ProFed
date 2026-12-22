# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import time
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from profed.components.api.c2s.profed.organizations import router as organizations_module
from profed.components.api.c2s.shared.auth import current_user
from profed.components.api.c2s.shared.media import pictures
from profed.components.api.c2s.shared.organizations import storage as organizations_storage
from profed.components.api.c2s.v1.accounts import router as accounts_module
from profed.components.api.config import cfg
from profed.models.mastodon import Account, placeholder_avatar, placeholder_header
from profed.topics import organizations_topic, users_topic

from _fakes import FakeOrganizations, organization_row
from _fakes.pictures import encoded, halves, needs_exiftool, opened, personal, tag, tagged


def alice(**pictures_shown):
    return Account(id="1",
                   username="alice",
                   acct="alice",
                   display_name="Alice",
                   url="https://example.com/@alice",
                   source={"privacy": "public", "sensitive": False, "language": "en", "note": "", "fields": []},
                   **pictures_shown)


def as_alice():
    return {"preferred_username": "alice", "sub": "alice"}


def bob_for_amce():
    return {"preferred_username": "amce_", "sub": "amce_", "person": "bob", "organization": "o1"}


def a_reference(media_id):
    return {"media_id": media_id, "variants": ["large", "small"]}


@pytest.fixture
def served(monkeypatch, api_config, fake_bus, fake_media_storage):
    monkeypatch.setitem(cfg, "image_size_limit", 100_000)

    def client(claims, account, **profile):
        store = FakeOrganizations([organization_row(**profile)], [("o1", "bob", "member")])
        monkeypatch.setattr(accounts_module, "credential_account", AsyncMock(return_value=account))
        monkeypatch.setattr(organizations_storage, "storage", AsyncMock(return_value=store))
        app = FastAPI()
        app.include_router(accounts_module.router)
        app.include_router(organizations_module.router)
        app.dependency_overrides[current_user] = lambda: claims
        return TestClient(app)

    return client


def picture(image=None, name="me.jpg"):
    return (name, encoded(image or halves()), "image/jpeg")


def published(fake_bus, topic):
    return [(event["event_type"], event["object_id"], event["payload"]) for event in fake_bus.topic(topic).published]


def awaited(fake_bus, topic, count):
    deadline = time.monotonic() + 20
    while len(published(fake_bus, topic)) < count and time.monotonic() < deadline:
        time.sleep(0.02)
    return published(fake_bus, topic)


def test_an_avatar_is_answered_at_once_and_scaled_afterwards(served, fake_bus, fake_media_storage):
    with served(as_alice(), alice()) as client:
        response = client.patch("/accounts/update_credentials",
                                files={"avatar": picture()},
                                data={"profed_avatar_crop": "300, 0, 300"})
        events = awaited(fake_bus, "users", 2)

    [(uploaded, media_id, stored)] = [event for event in published(fake_bus, "media") if event[0] == "uploaded"]

    assert response.status_code == 200
    assert response.json()["avatar"] == response.json()["avatar_static"] == f"https://fake.example.com/{media_id}"
    assert response.json()["header"] == placeholder_header()
    assert (stored["content_type"], stored["uploader"]) == ("image/jpeg", "alice@example.com")
    assert (stored["metadata"]["width"], stored["metadata"]["height"], "person" in stored) == (300, 300, False)
    assert events[0] == ("avatar_changed", "alice", {"media_id": media_id, "variants": []})
    assert (events[1][:2], sorted(events[1][2]["variants"])) == (("image_scaled", "alice"), ["large", "small"])
    assert events[1][2]["media_id"] == media_id
    assert [opened(fake_media_storage._files[f"{media_id}_{variant}"][0]).size
            for variant in ("large", "small")] == [(400, 400), (80, 80)]


def test_an_app_that_sends_no_crop_gets_the_middle_of_its_avatar(served, fake_media_storage):
    served(as_alice(), alice()).patch("/accounts/update_credentials", files={"avatar": picture(), "header": picture()})

    assert [opened(data).size for data, _ in list(fake_media_storage._files.values())[:2]] == [(300, 300), (600, 300)]


@needs_exiftool()
@pytest.mark.parametrize("fields, kept", [({}, [False, False]),
                                          ({"profed_avatar_keep_private": "true"}, [True, False]),
                                          ({"profed_header_keep_private": "true"}, [False, True])],
                         ids=("neither", "avatar", "header"))
def test_private_data_stays_only_where_it_was_asked_for(served, fake_media_storage, fields, kept):
    private = ("me.jpg", tagged(encoded(halves()), *personal()), "image/jpeg")

    served(as_alice(), alice()).patch("/accounts/update_credentials",
                                      files={"avatar": private, "header": private},
                                      data=fields)

    assert [tag(data, "GPSLatitude") != "" for data, _ in list(fake_media_storage._files.values())[:2]] == kept


def test_every_event_passes_the_checks_of_its_topic(served, fake_bus, fake_media_storage):
    with served(as_alice(), alice()) as client:
        client.patch("/accounts/update_credentials", files={"avatar": picture(), "header": picture()})
        events = awaited(fake_bus, "users", 4)

    assert sorted(verb for verb, _, _ in events) == ["avatar_changed", "header_changed", "image_scaled", "image_scaled"]
    assert sorted(variant
                  for verb, _, payload in events
                  if verb == "image_scaled"
                  for variant in payload["variants"]) == ["large", "small", "wide"]
    assert all(users_topic.validate_users_event(verb, payload) for verb, _, payload in events)


def test_what_could_not_be_scaled_is_not_named(served, fake_bus, monkeypatch):
    async def only_small(media_id, variant, **_):
        if variant != "small":
            raise OSError("no")

    monkeypatch.setattr(pictures, "scale_image", only_small)

    with served(as_alice(), alice()) as client:
        client.patch("/accounts/update_credentials", files={"avatar": picture()})
        events = awaited(fake_bus, "users", 2)

    assert events[1][2]["variants"] == ["small"]


def test_nothing_scaled_is_nothing_written(served, fake_bus, monkeypatch):
    monkeypatch.setattr(pictures, "scale_image", AsyncMock(side_effect=OSError("no")))

    with served(as_alice(), alice()) as client:
        client.patch("/accounts/update_credentials", files={"avatar": picture()})
        time.sleep(0.2)

    assert [verb for verb, _, _ in published(fake_bus, "users")] == ["avatar_changed"]


def test_the_first_save_puts_the_picture_into_the_account(served, fake_bus):
    response = served(as_alice(), None).patch("/accounts/update_credentials",
                                              files={"avatar": picture()},
                                              data={"display_name": "Alice", "profed_remove_header": "true"})

    verb, _, payload = published(fake_bus, "users")[0]

    assert (response.status_code, verb) == (202, "created")
    assert payload["avatar"] == {"media_id": published(fake_bus, "media")[0][1], "variants": []}
    assert "header" not in payload
    assert users_topic.validate_users_event(verb, payload) is not None


@pytest.mark.parametrize("files, data, detail", [
    ({"avatar": ("a.txt", b"text", "image/jpeg")}, {}, "unsupported_media_type"),
    ({"avatar": ("a.jpg", b"x" * 100_001, "image/jpeg")}, {}, "file_too_large"),
    ({"avatar": picture()}, {"profed_avatar_crop": "300,0,301"}, "invalid_crop"),
    ({"avatar": picture()}, {"profed_avatar_crop": "a,b,c"}, "invalid_crop"),
    ({"avatar": picture()}, {"profed_avatar_crop": "1,2"}, "invalid_crop"),
    ({"avatar": picture()}, {"profed_avatar_crop": "0,0,100,600"}, "invalid_crop"),
    ({"avatar": picture()}, {"profed_avatar_crop": "0,0,100,300,600"}, "invalid_crop"),
    ({"avatar": picture(), "header": ("a.txt", b"text", "image/jpeg")}, {}, "unsupported_media_type")],
    ids=("text", "size", "outside", "letters", "short", "half a size", "another size", "second"))
@pytest.mark.parametrize("claims", [as_alice(), bob_for_amce()])
def test_an_unusable_picture_writes_nothing(served, fake_bus, fake_media_storage, claims, files, data, detail):
    response = served(claims, alice()).patch("/accounts/update_credentials",
                                             files=files,
                                             data={"display_name": "New", "source[privacy]": "private", **data})

    assert (response.status_code, response.json()["detail"]) == (422, detail)
    assert (fake_bus.published_topics(), fake_media_storage._files) == ([], {})


def test_an_unusable_profile_stores_no_picture(served, fake_bus, fake_media_storage):
    response = served(as_alice(), alice()).patch("/accounts/update_credentials",
                                                 files={"avatar": picture()},
                                                 data={"profed_resume": "not json"})

    assert response.status_code == 422
    assert (fake_bus.published_topics(), fake_media_storage._files) == ([], {})


def test_an_empty_file_field_changes_nothing(served, fake_bus):
    response = served(as_alice(), alice(avatar="https://example.com/a")).patch(
        "/accounts/update_credentials",
        content=b'--b\r\nContent-Disposition: form-data; name="avatar"; filename=""\r\n'
                b'Content-Type: application/octet-stream\r\n\r\n\r\n--b--\r\n',
        headers={"Content-Type": "multipart/form-data; boundary=b"})

    assert (response.status_code, response.json()["avatar"]) == (200, "https://example.com/a")
    assert fake_bus.published_topics() == []


def test_a_new_picture_wins_over_removing(served, fake_bus):
    served(as_alice(), alice(avatar="https://example.com/a")).patch("/accounts/update_credentials",
                                                                    files={"avatar": picture()},
                                                                    data={"profed_remove_avatar": "true"})

    assert published(fake_bus, "users")[0][2]["media_id"] == published(fake_bus, "media")[0][1]


@pytest.mark.parametrize("kind, placeholder", [("avatar", placeholder_avatar), ("header", placeholder_header)])
def test_a_picture_can_be_taken_off(served, fake_bus, kind, placeholder):
    response = served(as_alice(), alice(**{kind: "https://example.com/a"})).delete(f"/profile/{kind}")

    assert (response.status_code, response.json()[kind]) == (200, placeholder())
    assert published(fake_bus, "users") == [(f"{kind}_changed", "alice", {})]


@pytest.mark.parametrize("kind", ("avatar", "header"))
def test_taking_off_nothing_writes_nothing(served, fake_bus, kind):
    assert served(as_alice(), alice()).delete(f"/profile/{kind}").status_code == 200
    assert fake_bus.published_topics() == []


def test_taking_off_without_an_account_is_not_found(served, fake_bus):
    assert served(as_alice(), None).delete("/profile/avatar").status_code == 404
    assert fake_bus.published_topics() == []


@pytest.mark.parametrize("claims, path, person", [(bob_for_amce(), "/accounts/update_credentials", "bob"),
                                                  ({"preferred_username": "bob", "sub": "bob"},
                                                   "/organizations/o1",
                                                   None)])
def test_an_organization_gets_its_pictures(served, fake_bus, claims, path, person):
    with served(claims, alice()) as client:
        response = client.patch(path, files={"header": picture()}, data={"profed_header_crop": "0,0,600,600,300"})
        events = awaited(fake_bus, "organizations", 2)

    [(_, media_id, stored)] = [event for event in published(fake_bus, "media") if event[0] == "uploaded"]

    assert response.json().get("profile", response.json())["header"] == f"https://fake.example.com/{media_id}"
    assert (stored["uploader"], stored.get("person")) == ("amce_@example.com", person)
    assert events == [("profile_edited",
                       "o1",
                       {"by": "bob", "profile": {"header": {"media_id": media_id, "variants": []}}}),
                      ("image_scaled", "o1", {"media_id": media_id, "variants": ["wide"]})]
    assert published(fake_bus, "users") == []


def test_an_organization_takes_its_picture_off(served, fake_bus):
    account = alice(avatar="https://example.com/a")

    response = served(bob_for_amce(), account, avatar=a_reference("m1")).delete("/profile/avatar")

    assert response.json()["avatar"] == placeholder_avatar()
    assert published(fake_bus, "organizations") == [("profile_edited",
                                                     "o1",
                                                     {"by": "bob", "profile": {"avatar": None}})]


@pytest.mark.parametrize("files, data", [({"avatar": picture()}, {}), ({}, {"profed_remove_avatar": "true"})],
                         ids=("new", "removed"))
def test_the_topic_of_the_organizations_keeps_what_is_written(served, fake_bus, files, data):
    served(bob_for_amce(), alice(), avatar=a_reference("m1")).patch("/accounts/update_credentials",
                                                                    files=files,
                                                                    data=data)

    [(verb, _, payload)] = [event for event in published(fake_bus, "organizations") if event[0] == "profile_edited"]
    kept = organizations_topic.validate_organizations_event(verb, payload)

    assert kept is not None
    assert kept["profile"].keys() == payload["profile"].keys() == {"avatar"}
    assert (kept["profile"]["avatar"] or {}).get("media_id") == (payload["profile"]["avatar"] or {}).get("media_id")


def test_an_organization_without_a_picture_has_none_to_take_off(served, fake_bus):
    assert served(bob_for_amce(), alice()).delete("/profile/avatar").status_code == 200
    assert fake_bus.published_topics() == []


def test_a_country_nobody_knows_stores_no_picture(served, fake_bus, fake_media_storage):
    response = served({"preferred_username": "alice", "sub": "alice"}, alice()).patch(
        "/organizations/o1",
        files={"avatar": picture()},
        data={"locations[0][name]": "Lab", "locations[0][country]": "Switzerland"})

    assert (response.status_code, fake_bus.published_topics(), fake_media_storage._files) == (422, [], {})

