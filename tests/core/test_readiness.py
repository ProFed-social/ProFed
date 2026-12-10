# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio
import logging
import pytest

from profed.core.readiness import Readiness


def test_a_barrier_without_components_is_open_from_the_start():
    assert Readiness([]).opened.is_set()


def test_a_barrier_stays_closed_while_a_component_is_missing():
    readiness = Readiness(["alpha", "beta"])

    readiness.reporter("alpha")()

    assert not readiness.opened.is_set()
    assert readiness.pending() == frozenset({"beta"})


def test_a_barrier_opens_once_every_component_has_reported():
    readiness = Readiness(["alpha", "beta"])

    readiness.reporter("beta")()
    readiness.reporter("alpha")()

    assert readiness.opened.is_set()
    assert readiness.pending() == frozenset()


def test_reporting_twice_is_harmless():
    readiness = Readiness(["alpha"])
    report = readiness.reporter("alpha")

    report()
    report()

    assert readiness.opened.is_set()


@pytest.mark.asyncio
async def test_the_watch_returns_as_soon_as_the_barrier_is_open():
    readiness = Readiness(["alpha"])
    watcher = asyncio.create_task(readiness.watch(30))

    await asyncio.sleep(0)
    readiness.reporter("alpha")()

    await asyncio.wait_for(watcher, 1)


@pytest.mark.asyncio
async def test_the_watch_names_the_components_it_is_waiting_for(caplog):
    readiness = Readiness(["alpha", "beta"])
    readiness.reporter("beta")()
    watcher = asyncio.create_task(readiness.watch(0.01))

    with caplog.at_level(logging.ERROR):
        await asyncio.sleep(0.05)

    watcher.cancel()
    await asyncio.gather(watcher, return_exceptions=True)

    assert any("alpha" in record.getMessage() for record in caplog.records)
    assert not any("beta" in record.getMessage() for record in caplog.records)

