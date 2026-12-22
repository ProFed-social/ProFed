# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest
from unittest.mock import AsyncMock, patch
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
    return {"preferred_username": "amce_", "sub": "amce_", "person": "alice", "organization": "o1"}


def uploaded_with(claims):
    upload = AsyncMock(return_value={})
    media_module.init({})
    app = FastAPI()
    app.include_router(media_module.router)
    app.dependency_overrides[current_user] = lambda: claims
    with patch.object(media_module, "process_upload", upload):
        TestClient(app).post("/media", files={"file": ("chart.png", b"png", "image/png")})

    return upload.await_args_list[0]


def test_an_upload_for_an_organization_records_the_person():
    called = uploaded_with(acting_claims())

    assert (called.args[0], called.kwargs) == ("amce_", {"person": "alice"})


def test_an_upload_for_oneself_records_nobody_else():
    assert uploaded_with(CLAIMS).kwargs == {}

