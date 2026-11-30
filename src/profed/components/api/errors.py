# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import logging

from fastapi import Request
from fastapi.responses import JSONResponse

from profed.core.readiness import NotReady


logger = logging.getLogger(__name__)

RETRY_AFTER = "5"


async def not_ready(request: Request, error: NotReady) -> JSONResponse:
    logger.warning("not ready for %s %s: %s", request.method, request.url.path, error)

    return JSONResponse({"detail": "not ready"},
                        status_code=503,
                        headers={"Retry-After": RETRY_AFTER})


def mount(app) -> None:
    app.add_exception_handler(NotReady, not_ready)

