# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from importlib import import_module
from profed.core.config import config
from profed.core.config.database import with_database_defaults
from profed.core.readiness import NotReady
from .tick import keep_ticking, TICK
from .catch_up import CatchUp


__all__ = ["CatchUp", "TICK", "init_message_bus", "message_bus", "run_tickers"]

_instance = None


def _settings() -> dict:
    return with_database_defaults(config().get("message_bus", {}), config().get("database", {}))


async def init_message_bus(topic_names) -> None:
    global _instance
    if _instance is not None:
        return

    cfg = _settings()
    mod = import_module(f".{cfg.get('type', 'postgresql')}", package=__name__)
    _instance = await mod.init(cfg, topic_names)


def message_bus():
    if _instance is None:
        raise NotReady("Message bus not initialized. Call init(config) first.")
    return _instance


async def run_tickers(topic_names) -> None:
    await keep_ticking(message_bus(), _settings(), topic_names)

