# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from profed.core.readiness import Ready
from .reconciler import run_reconcile


async def InstanceActor(config: dict, ready: Ready) -> None:
    await run_reconcile(config)
    ready()

