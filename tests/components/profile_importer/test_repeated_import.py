# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import sys
from types import SimpleNamespace

import pytest

from profed.components.profile_importer import importer
from profed.models import UserProfile

from _fakes.pictures import encoded, halves


def addresses() -> dict[str, str]:
    return {"avatar": "https://example.com/me.jpg", "header": "https://example.com/banner.jpg"}


@pytest.fixture
def site(monkeypatch, api_config):
    pictures = {addresses()["avatar"]: encoded(halves(60, 60)), addresses()["header"]: encoded(halves(60, 20))}

    class Website:
        async def head(self, url, **_):
            return SimpleNamespace(headers={})

        async def get(self, url, **_):
            return SimpleNamespace(content=pictures[url], headers={"content-type": "image/jpeg"})

    async def profile(*_):
        return UserProfile(username="alice", name="Alice"), {kind: url
                                                             for kind, url in addresses().items()
                                                             if url in pictures}

    monkeypatch.setattr(sys.modules["profed.media.download"], "HttpClient", Website)
    monkeypatch.setattr(importer, "_fetch_remote_profile", profile)
    return pictures


async def imported(fake_bus) -> list[str]:
    before = len(fake_bus.topic("users").published)
    await importer.run_import("alice", "https://example.com/")
    return [event["event_type"] for event in fake_bus.topic("users").published[before:]]


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ("avatar", "header"))
async def test_a_new_picture_is_written_once(site, fake_bus, fake_media_storage, kind):
    await imported(fake_bus)
    site[addresses()[kind]] = encoded(halves(60, 60, "blue", "red"))

    assert [await imported(fake_bus) for _ in range(3)] == [[f"{kind}_changed"], [], []]


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ("avatar", "header"))
async def test_a_picture_that_is_gone_is_removed_once(site, fake_bus, fake_media_storage, kind):
    await imported(fake_bus)
    del site[addresses()[kind]]

    assert [await imported(fake_bus) for _ in range(2)] == [[f"{kind}_changed"], []]

