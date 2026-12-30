# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio
import logging
from functools import partial

import uvicorn
from fastapi import FastAPI
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse
from starlette.responses import Response as StarletteResponse

from profed.core.component_manager import collect_component_hooks, run
from profed.core.config import config
from profed.core.message_bus import init_message_bus, run_tickers
from profed.core.persistence import projections
from profed.core.readiness import NOT_READY_BODY, RETRY_AFTER
from profed.sanitize import sanitize_as_object
from profed.topics import names


def standard_components() -> list[str]:
    return ["api",
            "client",
            "instance_actor",
            "user_person",
            "organization_actor",
            "person_activities",
            "organization_activities",
            "polish_activities",
            "preview_activities",
            "media_files",
            "person_account",
            "organization_account",
            "local_accounts",
            "remote_accounts",
            "local_delivery",
            "activity_resolver",
            "actor_extractor",
            "account_resolver",
            "me_links",
            "link_previews",
            "known_servers",
            "normalize_reactions",
            "reaction_collections",
            "remote_outboxes",
            "own_statuses",
            "own_timeline",
            "incoming_timeline",
            "delivery_splitter",
            "delivery_distributor",
            "follow_handler",
            "accept_handler",
            "move_handler"]


class ReadinessMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, opened: asyncio.Event):
        super().__init__(app)
        self._opened = opened

    async def dispatch(self, request, call_next):
        return (await call_next(request)
                if self._opened.is_set() else
                JSONResponse(NOT_READY_BODY,
                             status_code=503,
                             headers={"Retry-After": RETRY_AFTER}))


class ProxyAuthMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, proxy_token: str):
        super().__init__(app)
        self._proxy_token = proxy_token

    async def dispatch(self, request, call_next):
        if request.headers.get("x-forwarded-proto") != "https":
            return StarletteResponse(status_code=400, content="HTTPS required")

        if self._proxy_token not in ("", request.headers.get("x-internal-token")):
            return StarletteResponse(status_code=403, content="Missing or invalid proxy token")

        return await call_next(request)


async def mounted_app(mounts, cfg, proxy_token: str, opened: asyncio.Event) -> FastAPI:
    app = FastAPI(title="ProFed")
    app.add_middleware(ReadinessMiddleware, opened=opened)
    app.add_middleware(ProxyAuthMiddleware, proxy_token=proxy_token)

    await asyncio.gather(*(hook(app, cfg.get(name, {})) for name, hook in mounts.items()))

    return app


async def web_service(readiness):
    cfg = config()

    mounts = collect_component_hooks(cfg["profed"]["run"], "mount_endpoints")
    if not mounts:
        return

    web = cfg.get("web_server", {})
    if "proxy_token" not in web:
        raise RuntimeError('proxy_token is required in [web_server] config. '
                           'Set to empty string ("") to disable the token check.')

    app = await mounted_app(mounts, cfg, web["proxy_token"], readiness.opened)

    server = uvicorn.Server(uvicorn.Config(app,
                                           host=web.get("listen_host", "127.0.0.1"),
                                           port=int(web.get("listen_port", 8000)),
                                           loop="asyncio"))
    await server.serve()


if __name__ == "__main__":
    config.set_defaults({"profed": {"run": standard_components(),
                                    "http_client_timeout": 5,
                                    "readiness_timeout": 360,
                                    "admin_username": "admin"}})
    cfg = config()

    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s %(message)s")
    level = cfg.get("logging", {}).get("level", "INFO")
    logging.getLogger().setLevel(getattr(logging, level.upper()))

    projections.configure_defaults(sanitize=sanitize_as_object,
                                   correction_verb_map={"Create": "Update", "created": "updated"})

    run(cfg,
        init=[partial(init_message_bus, names())],
        services=[web_service],
        companions=[partial(run_tickers, names())])

