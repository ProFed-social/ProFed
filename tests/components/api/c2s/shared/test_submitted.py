# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from typing import Annotated

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from profed.components.api.c2s.shared.submitted import submitted


@pytest.fixture
def client():
    app = FastAPI()

    @app.api_route("/", methods=["POST", "DELETE"])
    async def echoed(fields: Annotated[dict, Depends(submitted)]):
        return fields

    return TestClient(app)


@pytest.mark.parametrize("request_with", [{"params": {"album": "Unused"}},
                                          {"data": {"album": "Unused"}},
                                          {"files": {"album": (None, "Unused")}},
                                          {"json": {"album": "Unused"}},
                                          {"params": {"album": "Unused"}, "json": None},
                                          {"content": '{"album": "Unused"}',
                                           "headers": {"Content-Type": "application/json; charset=utf-8"}},
                                          {"params": {"album": "Wall Photos"}, "data": {"album": "Unused"}}])
def test_fields_arrive_whichever_way_they_are_sent(client, request_with):
    assert client.request("POST", "/", **request_with).json() == {"album": "Unused"}


@pytest.mark.parametrize("body", ["", "null", "[]", "7"])
def test_a_document_without_fields_has_none(client, body):
    response = client.request("DELETE",
                              "/?album=Unused",
                              content=body,
                              headers={"Content-Type": "application/json; charset=utf-8"})

    assert (response.status_code, response.json()) == (200, {"album": "Unused"})


def test_a_broken_document_is_refused(client):
    response = client.post("/", content="{", headers={"Content-Type": "application/json"})

    assert (response.status_code, response.json()) == (400, {"detail": "malformed_json"})

