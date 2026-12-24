# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from unittest.mock import AsyncMock, patch

import httpx
import pytest

from profed.components.profile_importer.fetcher import fetch_mf2


def page():
    return """<div class="h-card"><a class="p-name u-url" href="/alice">Alice</a></div>"""


@pytest.mark.parametrize("response", [httpx.Response(200, html=page()),
                                      httpx.Response(200,
                                                     json={"items": [{"type": ["h-card"],
                                                                      "properties": {"name": ["Alice"]}}]})])
async def test_a_profile_is_read_from_a_page_or_from_its_data(response):
    with patch("profed.components.profile_importer.fetcher.HttpClient.get", AsyncMock(return_value=response)):
        found = await fetch_mf2("https://a.example/")

    assert found["items"][0]["properties"]["name"] == ["Alice"]

