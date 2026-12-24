# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime, timezone
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from profed.components.api.s2s.actor import projection as actor_projection
from profed.components.api.s2s.actor import router as actor_router
from profed.components.api.s2s.actor import storage as actor_storage
from profed.components.api.s2s.inbox import projection as inbox_projection
from profed.components.api.s2s.inbox import storage as inbox_storage
from profed.models.activity_pub import Organization

from _fakes import FakeKeyValueStorage, configured


@pytest.fixture(autouse=True)
def instance():
    with configured({"profed": {"run": ""}, "web_server": {"domain": "profed.example"}}):
        yield


def document(organization_id="4f2a_", handle="amce_"):
    return Organization.from_profile(organization_id,
                                     handle,
                                     {"name": "AMCE Solutions", "slogan": "We make things", "kind": "nonprofit"},
                                     "PUBLIC KEY",
                                     "2026-12-19T10:00:00+00:00").model_dump(by_alias=True, exclude_none=True)


def message(sequence_id, event_type, name, payload):
    return (sequence_id, event_type, name, datetime(2026, 12, 19, tzinfo=timezone.utc), payload)


@pytest.fixture
def documents():
    backup = actor_storage._instance
    actor_storage._instance = FakeKeyValueStorage()
    yield actor_storage._instance
    actor_storage._instance = backup


def names(storage_module):
    known = Mock(add=AsyncMock(), delete=AsyncMock(), ensure_schema=AsyncMock())
    storage_module.overwrite(known)
    return known


async def followed(fake_bus, projection, *messages):
    fake_bus.topic("organization_actors").messages = list(messages)
    projection.reset_last_seen(0)
    await projection.handle_user_events()


async def test_the_actor_endpoint_serves_an_organization(fake_bus, documents):
    await followed(fake_bus, actor_projection, message(1, "created", "4f2a_", document()))
    app = FastAPI()
    app.include_router(actor_router.router)

    response = TestClient(app).get("/actors/4f2a_")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/activity+json")
    assert {key: response.json()[key] for key in ("type", "preferredUsername", "slogan", "classification")} == {
        "type": "Organization",
        "preferredUsername": "amce_",
        "slogan": "We make things",
        "classification": "nonprofit"}
    assert response.json()["@context"] == document()["@context"]
    assert {"resume", "manuallyApprovesFollowers", "discoverable"}.isdisjoint(response.json())


async def test_a_deleted_organization_is_gone_from_the_actor_endpoint(fake_bus, documents):
    await followed(fake_bus,
                   actor_projection,
                   message(1, "created", "5e3b_", document("5e3b_", "press.amce_")),
                   message(2, "deleted", "5e3b_", {}))
    app = FastAPI()
    app.include_router(actor_router.router)

    assert TestClient(app).get("/actors/5e3b_").status_code == 404


async def test_the_handle_of_an_organization_is_no_address(fake_bus, documents):
    await followed(fake_bus, actor_projection, message(1, "created", "4f2a_", document()))
    app = FastAPI()
    app.include_router(actor_router.router)

    assert TestClient(app).get("/actors/amce_").status_code == 404


async def test_the_inbox_knows_an_organization(fake_bus):
    known = names(inbox_storage)

    await followed(fake_bus,
                   inbox_projection,
                   message(1, "created", "4f2a_", document()),
                   message(2, "deleted", "4f2a_", {}))

    known.add.assert_awaited_once_with("4f2a_")
    known.delete.assert_awaited_once_with("4f2a_")


def everybody(fake_bus):
    fake_bus.topic("person").messages = [message(1, "created", "alice", {"id": "https://profed.example/actors/alice",
                                                                         "preferredUsername": "alice"})]
    fake_bus.topic("organization_actors").messages = [message(1, "created", "4f2a_", document())]


async def test_a_rebuilt_inbox_knows_persons_and_organizations(fake_bus):
    known = names(inbox_storage)
    everybody(fake_bus)

    await inbox_projection.rebuild()

    assert {call.args[0] for call in known.add.await_args_list} == {"alice", "4f2a_"}


async def test_a_rebuilt_actor_endpoint_knows_persons_and_organizations(fake_bus, documents):
    everybody(fake_bus)

    await actor_projection.rebuild()

    assert set(documents.rows) == {"alice", "4f2a_"}


async def test_a_snapshot_is_kept_under_the_address(fake_bus, documents):
    known = names(inbox_storage)
    fake_bus.topic("organization_actors").snapshots = [(7, [document()])]

    await actor_projection.rebuild()
    await inbox_projection.rebuild()

    assert set(documents.rows) == {"4f2a_"}
    known.add.assert_awaited_once_with("4f2a_")

