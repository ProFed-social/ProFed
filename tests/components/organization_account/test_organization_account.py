# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime, timezone
from unittest.mock import AsyncMock

import pytest

from profed.components.organization_account import storage as storage_module
from profed.components.organization_account import translator
from profed.core.message_bus.source_key import source_key
from profed.identity import account_id

from _fakes import configured


class Counts:
    def __init__(self):
        self.edges = set()
        self.statuses = set()

    async def add_edge(self, follower, following):
        known = (follower, following) in self.edges
        self.edges.add((follower, following))
        return not known

    async def remove_edge(self, follower, following):
        known = (follower, following) in self.edges
        self.edges.discard((follower, following))
        return known

    async def count_followers(self, actor_url):
        return sum(1 for _, following in self.edges if following == actor_url)

    async def count_following(self, actor_url):
        return sum(1 for follower, _ in self.edges if follower == actor_url)

    async def count_follows(self, actor_url):
        return await self.count_followers(actor_url), await self.count_following(actor_url)

    async def add_status(self, username, status_id):
        known = (username, status_id) in self.statuses
        self.statuses.add((username, status_id))
        return not known

    async def remove_status(self, username, status_id):
        known = (username, status_id) in self.statuses
        self.statuses.discard((username, status_id))
        return known

    async def count_statuses(self, username):
        return sum(1 for owner, _ in self.statuses if owner == username)


@pytest.fixture(autouse=True)
def instance():
    with configured({"profed": {"run": ""}, "web_server": {"domain": "profed.example"}}):
        yield


@pytest.fixture
def counts(monkeypatch):
    fake = Counts()
    monkeypatch.setattr(storage_module, "storage", AsyncMock(return_value=fake))
    return fake


def actor_url(name):
    return f"https://profed.example/actors/{name}"


def actor(organization_id="4f2a_", handle="amce_"):
    return {"id": actor_url(organization_id),
            "type": "Organization",
            "preferredUsername": handle,
            "url": f"https://profed.example/@{handle}",
            "name": "AMCE Solutions",
            "inbox": f"{actor_url(organization_id)}/inbox",
            "outbox": f"{actor_url(organization_id)}/outbox",
            "published": "2026-12-19T10:00:00+00:00"}


def message(sequence_id, event_type, object_id, payload):
    return (sequence_id, event_type, object_id, datetime(2026, 12, 19, tzinfo=timezone.utc), payload)


def accounts(fake_bus):
    return fake_bus.topic("accounts").published


async def test_an_organization_becomes_an_account(fake_bus, counts):
    fake_bus.topic("organization_actors").messages = [message(3, "created", "4f2a_", actor())]

    await translator.handle_organization_events()

    [event] = accounts(fake_bus)
    assert (event["event_type"], event["object_id"]) == ("created", "4f2a_")
    assert {key: event["payload"][key] for key in ("id", "acct", "username", "uri", "url", "display_name")} == {
        "id": account_id("4f2a_@profed.example"),
        "acct": "amce_@profed.example",
        "username": "amce_",
        "uri": actor_url("4f2a_"),
        "url": "https://profed.example/@amce_",
        "display_name": "AMCE Solutions"}
    assert source_key("organization_actors").message_id(3) in fake_bus.topic("accounts")._published_ids


async def test_an_edited_organization_keeps_its_counts(fake_bus, counts):
    counts.edges.add((actor_url("alice"), actor_url("4f2a_")))
    counts.statuses.add(("4f2a_", "https://profed.example/notes/1"))
    fake_bus.topic("organization_actors").messages = [message(4, "updated", "4f2a_", actor())]

    await translator.handle_organization_events()

    [event] = accounts(fake_bus)
    assert (event["payload"]["followers_count"], event["payload"]["statuses_count"]) == (1, 1)


async def test_a_deleted_organization_is_no_account_any_more(fake_bus, counts):
    fake_bus.topic("organization_actors").messages = [message(5, "deleted", "4f2a_", {})]

    await translator.handle_organization_events()

    assert [(event["event_type"], event["object_id"], event["payload"]) for event in accounts(fake_bus)] == [
        ("deleted", "4f2a_", {})]


async def test_a_person_following_an_organization_counts_for_the_organization(fake_bus, counts):
    fake_bus.topic("followers").messages = [message(1, "accepted", f"{actor_url('alice')}|{actor_url('4f2a_')}", {})]

    await translator.handle_followers_events()

    assert [(event["event_type"], event["object_id"], event["payload"]) for event in accounts(fake_bus)] == [
        ("followers_changed", "4f2a_", {"count": 1})]


async def test_edges_between_persons_are_counted_elsewhere(fake_bus, counts):
    fake_bus.topic("followers").messages = [message(1, "accepted", f"{actor_url('alice')}|{actor_url('bob')}", {})]

    await translator.handle_followers_events()

    assert accounts(fake_bus) == []


async def test_an_organization_that_is_not_followed_any_more_counts_down(fake_bus, counts):
    counts.edges.add((actor_url("alice"), actor_url("4f2a_")))
    fake_bus.topic("followers").messages = [message(2, "deleted", f"{actor_url('alice')}|{actor_url('4f2a_')}", {})]

    await translator.handle_followers_events()

    assert [event["payload"] for event in accounts(fake_bus)] == [{"count": 0}]


async def test_the_statuses_of_an_organization_are_counted(fake_bus, counts):
    fake_bus.topic("activities").messages = [message(1, "Create", "n1", {
        "username": "4f2a_",
        "activity": {"actor": actor_url("4f2a_"), "object": {"id": "n1", "type": "Note"}}})]

    await translator.handle_statuses_events()

    assert [(event["event_type"], event["object_id"], event["payload"]) for event in accounts(fake_bus)] == [
        ("statuses_changed", "4f2a_", {"count": 1})]


async def test_the_statuses_of_a_person_are_counted_elsewhere(fake_bus, counts):
    fake_bus.topic("activities").messages = [message(1, "Create", "n1", {
        "username": "alice",
        "activity": {"actor": actor_url("alice"), "object": {"id": "n1", "type": "Note"}}})]

    await translator.handle_statuses_events()

    assert accounts(fake_bus) == []

