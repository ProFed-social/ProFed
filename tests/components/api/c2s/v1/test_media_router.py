# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from unittest.mock import AsyncMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from profed.components.api.c2s.v1.media import router as media_module
from profed.components.api.c2s.shared.auth import current_user


CLAIMS = {"preferred_username": "alice", "sub": "alice"}


@pytest.fixture
def client():
    media_module.init({})
    app = FastAPI()
    app.include_router(media_module.router)
    app.dependency_overrides[current_user] = lambda: CLAIMS
    return TestClient(app)


def test_upload_media_returns_422(client):
    response = client.post("/media")

    assert response.status_code == 422


def test_media_active_flag_set_after_init():
    media_module.init({})

    assert media_module.active is True


def acting_claims():
    return {"preferred_username": "o1", "sub": "o1", "person": "alice", "organization": "o1"}


def uploaded_with(claims, **fields):
    upload = AsyncMock(return_value={})
    media_module.init({})
    app = FastAPI()
    app.include_router(media_module.router)
    app.dependency_overrides[current_user] = lambda: claims
    with patch.object(media_module, "process_upload", upload):
        TestClient(app).post("/media", files={"file": ("chart.png", b"png", "image/png")}, data=fields)

    return upload.await_args_list[0]


def test_an_upload_for_an_organization_records_the_person():
    called = uploaded_with(acting_claims())

    assert (called.args[0], called.kwargs) == ("o1", {"person": "alice", "keep_private": False})


def test_an_upload_for_oneself_records_nobody_else():
    assert "person" not in uploaded_with(CLAIMS).kwargs


@pytest.mark.parametrize("fields, kept", [({}, False),
                                          ({"profed_keep_private": "false"}, False),
                                          ({"profed_keep_private": "true"}, True)])
def test_private_metadata_stays_only_on_request(fields, kept):
    assert uploaded_with(CLAIMS, **fields).kwargs["keep_private"] is kept


def deleting(client, found):
    with patch.object(media_module, "owned_file", AsyncMock(return_value=found)) as looked_up:
        return client.delete("/media/abc"), looked_up


def test_a_file_that_nothing_shows_is_deleted(client, fake_bus):
    response, looked_up = deleting(client, {"file_id": "abc", "free": True})

    assert (response.status_code, response.json()) == (200, {})
    looked_up.assert_awaited_once_with("abc", CLAIMS)
    assert [(event["event_type"], event["object_id"]) for event in fake_bus.topic("media").published] == \
           [("deleted", "abc")]


def test_a_file_in_use_stays(client, fake_bus):
    response, _ = deleting(client, {"file_id": "abc", "free": False})

    assert (response.status_code, response.json()) == (422, {"detail": "media_in_use"})
    assert fake_bus.topic("media").published == []


def test_a_file_of_somebody_else_is_not_found(client, fake_bus):
    response, _ = deleting(client, None)

    assert (response.status_code, response.json()) == (404, {"detail": "media_not_found"})
    assert fake_bus.topic("media").published == []


def chart(**fields) -> dict:
    return {"file_id": "abc",
            "url": "https://fake.example.com/abc",
            "content_type": "image/png",
            "filename": "chart.png",
            "description": "A chart",
            "width": 4,
            "height": 3,
            "variants": ["preview"],
            **fields}


def changing(client, found, **body):
    async def described(file: dict, description: str, claims: dict) -> dict:
        return {**file, "description": f"{description} of {claims['sub']}"}

    with patch.object(media_module, "owned_file", AsyncMock(return_value=found)), \
         patch.object(media_module, "described", described):
        return client.put("/media/abc", **body)


@pytest.mark.parametrize("body", [{"data": {"description": "Bars"}},
                                  {"json": {"description": "Bars"}},
                                  {"files": {"description": (None, "Bars")}}])
def test_a_description_can_be_changed_after_the_upload(client, fake_media_storage, body):
    response = changing(client, chart(), **body)

    assert (response.status_code, response.json()) == \
           (200, {"id": "abc",
                  "type": "image",
                  "url": "https://fake.example.com/abc",
                  "preview_url": "https://fake.example.com/abc_preview",
                  "mime_type": "image/png",
                  "filename": "chart.png",
                  "description": "Bars of alice",
                  "meta": {"original": {"width": 4, "height": 3}}})


def test_a_change_without_a_description_leaves_it_alone(client, fake_media_storage):
    assert changing(client, chart(), data={"focus": "0,0"}).json()["description"] == "A chart"


def test_a_description_has_to_be_a_text(client, fake_media_storage):
    response = changing(client, chart(), json={"description": 7})

    assert (response.status_code, response.json()) == (422, {"detail": "description_is_no_text"})


def test_a_file_of_somebody_else_cannot_be_described(client):
    response = changing(client, None, data={"description": "Bars"})

    assert (response.status_code, response.json()) == (404, {"detail": "media_not_found"})

