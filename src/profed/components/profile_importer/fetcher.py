# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from typing import cast
import mf2py
from profed.http.client import HttpClient


async def fetch_mf2(url: str) -> dict:
    def read(response) -> dict:
        return (response.json()
                if "application/json" in response.headers.get("content-type", "") else
                cast(dict, mf2py.parse(doc=response.text, url=url)))

    return read(await HttpClient().get(url, headers={"Accept": "text/html, application/json;q=0.9"}))

