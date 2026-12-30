# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime, timezone
from unittest.mock import AsyncMock, Mock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from profed.components.api.c2s.v1.media import router as media_module
from profed.components.api.c2s.shared.auth import current_user
from profed.components.api.c2s.shared.media.storage import Owner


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


def alice() -> Owner:
    return Owner("alice@example.com", "https://example.com/actors/alice", [], datetime.now(timezone.utc))


def deleting(client, found):
    store = Mock(file=AsyncMock(return_value=found))

    with patch.object(media_module.storage, "storage", AsyncMock(return_value=store)), \
         patch.object(media_module, "owner_of", AsyncMock(return_value=alice())):
        return client.delete("/media/abc"), store


def test_a_file_that_nothing_shows_is_deleted(client, fake_bus):
    response, store = deleting(client, {"file_id": "abc", "free": True})

    assert (response.status_code, response.json()) == (200, {})
    assert (store.file.await_args.args[0].uploader, store.file.await_args.args[1]) == ("alice@example.com", "abc")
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

