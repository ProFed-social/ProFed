# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import json
import logging
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from profed.components.api.s2s.inbox import service
from profed.components.api.s2s.inbox import storage as storage_module
from profed.components.api.s2s.inbox.router import router
from profed.http.signatures import generate_key_pair, sign_request


def alice():
    return "https://remote.example/users/alice"


def neighbour():
    return "https://remote.example/users/bob"


def eve():
    return "https://evil.example/users/eve"


@pytest.fixture(scope="module")
def keys():
    return {actor: generate_key_pair() for actor in (alice(), neighbour(), eve())}


@pytest.fixture
def send(fake_bus, keys, monkeypatch):
    async def known(address):
        return {"actor_url": address, "public_key_pem": keys[address][0]} if address in keys else None

    monkeypatch.setattr(service, "public_keys_storage", AsyncMock(return_value=Mock(signer=known)))
    storage_module.overwrite(Mock(exists=AsyncMock(return_value=True)))
    app = FastAPI()
    app.include_router(router)

    def sent(signer, activity):
        body = json.dumps(activity).encode()
        return TestClient(app).post("/actors/carol/inbox",
                                    content=body,
                                    headers=sign_request("POST",
                                                         "https://example.com/actors/carol/inbox",
                                                         body,
                                                         f"{signer}#main-key",
                                                         keys[signer][1])).status_code

    yield sent
    storage_module.overwrite(None)


def activity(event_type, actor, object, activity_id=None):
    return {"id": activity_id or f"{actor}#activities/1", "type": event_type, "actor": actor, "object": object}


def note(author):
    return {"id": f"{author}/notes/1", "type": "Note", "attributedTo": author, "content": "Hello"}


def arrived(fake_bus):
    return [(event["event_type"], event["payload"]["activity"]["actor"])
            for event in fake_bus.topic("incoming_activities").published]


@pytest.mark.parametrize("event_type, object", [("Create", note(alice())),
                                                ("Update", note(alice())),
                                                ("Update", {"id": alice(), "type": "Person"}),
                                                ("Delete", note(alice())["id"]),
                                                ("Delete", {"id": note(alice())["id"], "type": "Tombstone"}),
                                                ("Delete", alice()),
                                                ("Undo", {"id": f"{alice()}#follows/1", "type": "Follow"}),
                                                ("Undo", {"type": "Follow", "object": "https://example.com/x"}),
                                                ("Follow", "https://example.com/actors/carol"),
                                                ("Like", "https://example.com/actors/carol/notes/1"),
                                                ("Announce", note(eve())["id"]),
                                                ("Accept", {"id": "https://example.com/actors/carol#follows/1"})])
def test_everybody_speaks_for_themselves(fake_bus, send, event_type, object):
    assert send(alice(), activity(event_type, alice(), object)) == 202

    assert arrived(fake_bus) == [(event_type, alice())]


@pytest.mark.parametrize("signer", [eve(), neighbour()])
@pytest.mark.parametrize("event_type, object", [("Create", note(alice())),
                                                ("Delete", note(alice())["id"]),
                                                ("Follow", "https://example.com/actors/carol"),
                                                ("Accept", {"id": "https://example.com/actors/carol#follows/1"})])
def test_nobody_signs_for_somebody_else(fake_bus, send, signer, event_type, object):
    assert send(signer, activity(event_type, alice(), object)) == 202

    assert arrived(fake_bus) == []


@pytest.mark.parametrize("event_type", ["Create", "Update", "Delete", "Undo"])
@pytest.mark.parametrize("object", [note(alice()), note(alice())["id"]])
def test_nobody_touches_what_is_kept_elsewhere(fake_bus, send, event_type, object):
    assert send(eve(), activity(event_type, eve(), object)) == 202

    assert arrived(fake_bus) == []


def test_nobody_uses_the_identifier_of_an_activity_from_elsewhere(fake_bus, send):
    assert send(eve(), activity("Announce", eve(), note(eve())["id"], f"{alice()}#announces/1")) == 202

    assert arrived(fake_bus) == []


def test_an_activity_without_an_actor_is_nobodys(fake_bus, send):
    assert send(eve(), {"id": f"{eve()}#1", "type": "Like", "object": note(alice())["id"]}) == 202

    assert arrived(fake_bus) == []


def test_what_is_discarded_is_logged(fake_bus, send, caplog):
    with caplog.at_level(logging.INFO):
        send(eve(), activity("Create", alice(), note(alice())))

    assert f"inbox: discarding Create {alice()}#activities/1, signed by {eve()}" in caplog.messages

