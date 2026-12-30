# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import json

from fastapi import HTTPException, Request


async def submitted(request: Request) -> dict:
    async def document() -> dict:
        try:
            sent = json.loads(await request.body() or b"{}")
        except ValueError:
            raise HTTPException(status_code=400, detail="malformed_json")

        return sent if isinstance(sent, dict) else {}

    return {**request.query_params,
            **(await (document()
                      if request.headers.get("content-type", "").startswith("application/json") else
                      request.form()))}

