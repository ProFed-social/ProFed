# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from unittest.mock import AsyncMock, Mock

import pytest

from profed.components import remote_accounts


async def test_the_component_is_ready_and_ends_when_it_can_no_longer_follow_its_topic(monkeypatch):
    ready = Mock()
    monkeypatch.setattr(remote_accounts, "handle_events", AsyncMock(side_effect=ConnectionError("hung up")))

    with pytest.raises(ConnectionError):
        await remote_accounts.RemoteAccounts({}, ready)

    ready.assert_called_once_with()

