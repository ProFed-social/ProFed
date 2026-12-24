# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime, timezone
from unittest.mock import AsyncMock, Mock

import pytest

from profed.components.delivery_distributor import organization_keys
from profed.components.delivery_distributor import storage as storage_module


@pytest.fixture
def keys(monkeypatch):
    store = Mock(upsert_user_key=AsyncMock())
    monkeypatch.setattr(storage_module, "storage", AsyncMock(return_value=store))
    return store


def founded(handle):
    return {"by": "alice",
            "segment": handle[:-1].split(".")[0],
            "owner": {"user": "alice"},
            "public_key_pem": "PUBLIC KEY",
            "private_key_pem": "PRIVATE KEY"}


async def test_an_organization_signs_with_the_keys_it_was_founded_with(fake_bus, keys):
    fake_bus.topic("organizations").messages = [(1, "founded", "o1", datetime(2026, 12, 19, tzinfo=timezone.utc),
                                                 founded("press.amce_"))]

    await organization_keys.rebuild()

    keys.upsert_user_key.assert_awaited_once_with("o1", "PUBLIC KEY", "PRIVATE KEY")


async def test_a_deleted_organization_keeps_its_keys_for_the_deletion(fake_bus, keys):
    at = datetime(2026, 12, 19, tzinfo=timezone.utc)
    fake_bus.topic("organizations").messages = [(1, "founded", "o1", at, founded("amce_")),
                                                (2, "deleted", "o1", at, {"by": "alice"})]

    await organization_keys.rebuild()

    keys.upsert_user_key.assert_awaited_once()

