# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio
import sys
from types import ModuleType
from pytest import fixture, mark, raises

from profed.core.component_manager import run, Component, collect_component_hooks, ComponentError


@fixture
def mock_module():
    mod = ModuleType("profed.components.example")
    sys.modules["profed.components.example"] = mod
    exec("async def Example(cfg, ready):\n    assert(cfg[\"foo\"] == \"bar\")\n    ready()\n", mod.__dict__)


def test_component_manager_with_main(mock_module):
    run({"example": {"foo": "bar"}, "profed": {"run": ["example"], "readiness_timeout": 30}})


def test_component_manager_without_main(mock_module):
    run({"example": {"foo": "bar"}, "profed": {"run": ["example"], "readiness_timeout": 30}})


@mark.asyncio
async def test_component(mock_module):
    cmp = Component("example")
    await cmp({"foo": "bar"}, lambda: None)


@fixture
def fake_components():
    created = []

    def make(name, **attrs):
        full = f"profed.components.{name}"
        mod = ModuleType(full)
        for key, value in attrs.items():
            setattr(mod, key, value)
        sys.modules[full] = mod
        created.append(full)
    yield make
    for full in created:
        sys.modules.pop(full, None)


def test_collect_component_hooks_only_components_with_hook(fake_components):
    fake_components("alpha", mount_endpoints=lambda app, cfg: None)
    fake_components("beta")
    fake_components("gamma", mount_endpoints=lambda app, cfg: None)

    hooks = collect_component_hooks(["alpha", "beta", "gamma"], "mount_endpoints")

    assert list(hooks.keys()) == ["alpha", "gamma"]


def test_collect_component_hooks_empty_when_none_offer_it(fake_components):
    fake_components("alpha")
    fake_components("beta")

    assert collect_component_hooks(["alpha", "beta"], "mount_endpoints") == {}


def test_collect_component_hooks_preserves_runlist_order(fake_components):
    fake_components("gamma", mount_endpoints=lambda app, cfg: None)
    fake_components("alpha", mount_endpoints=lambda app, cfg: None)

    hooks = collect_component_hooks(["gamma", "alpha"], "mount_endpoints")

    assert list(hooks.keys()) == ["gamma", "alpha"]


def test_collect_component_hooks_accepts_string(fake_components):
    fake_components("alpha", mount_endpoints=lambda app, cfg: None)
    fake_components("beta", mount_endpoints=lambda app, cfg: None)

    hooks = collect_component_hooks("alpha beta", "mount_endpoints")

    assert list(hooks.keys()) == ["alpha", "beta"]


def test_collect_component_hooks_returns_the_attribute(fake_components):
    def my_hook(app, cfg):
        return None
    fake_components("alpha", mount_endpoints=my_hook)

    hooks = collect_component_hooks(["alpha"], "mount_endpoints")

    assert hooks["alpha"] is my_hook


def test_collect_component_hooks_raises_for_unimportable_component():
    with raises(ComponentError):
        collect_component_hooks(["does_not_exist_xyz"], "mount_endpoints")


def test_run_executes_services_alongside_components(mock_module):
    ran = []

    async def service(readiness):
        ran.append("service")

    run({"example": {"foo": "bar"}, "profed": {"run": ["example"], "readiness_timeout": 30}}, services=[service])

    assert ran == ["service"]


def test_run_with_empty_services(mock_module):
    run({"example": {"foo": "bar"}, "profed": {"run": ["example"], "readiness_timeout": 30}}, services=[])


def test_run_runs_services_after_init(mock_module):
    order = []

    async def init_fn():
        order.append("init")

    async def service(readiness):
        order.append("service")

    run({"example": {"foo": "bar"}, "profed": {"run": ["example"], "readiness_timeout": 30}},
        init=[init_fn],
        services=[service])

    assert order == ["init", "service"]


def test_run_reports_a_component_without_an_entry_as_ready(fake_components):
    fake_components("delta", Delta=None)
    seen = []

    async def service(readiness):
        await asyncio.wait_for(readiness.opened.wait(), 1)
        seen.append("open")

    run({"profed": {"run": ["delta"], "readiness_timeout": 30}}, services=[service])

    assert seen == ["open"]


def test_run_hands_the_readiness_to_the_services(mock_module):
    seen = []

    async def service(readiness):
        await asyncio.wait_for(readiness.opened.wait(), 1)
        seen.append(sorted(readiness.pending()))

    run({"example": {"foo": "bar"}, "profed": {"run": ["example"], "readiness_timeout": 30}}, services=[service])

    assert seen == [[]]


def test_run_keeps_the_barrier_closed_until_a_component_reports(fake_components):
    started = asyncio.Event()
    pending = []

    async def entry(config, ready):
        started.set()

    async def service(readiness):
        await asyncio.wait_for(started.wait(), 1)
        pending.append(sorted(readiness.pending()))

    fake_components("epsilon", Epsilon=entry)

    run({"profed": {"run": ["epsilon"], "readiness_timeout": 30}}, services=[service])

    assert pending == [["epsilon"]]


def test_run_ends_when_a_service_fails(fake_components):
    async def endless(config, ready):
        ready()
        await asyncio.Event().wait()

    async def failing(readiness):
        await readiness.opened.wait()
        raise ConnectionError("cannot go on")

    fake_components("zeta", Zeta=endless)

    with raises(ConnectionError, match="cannot go on"):
        run({"profed": {"run": ["zeta"], "readiness_timeout": 30}}, services=[failing])


def test_run_ends_when_the_initialization_fails(fake_components):
    async def failing():
        raise ConnectionError("cannot start")

    async def service(readiness):
        assert False, "must not run"

    fake_components("eta", Eta=None)

    with raises(ConnectionError, match="cannot start"):
        run({"profed": {"run": ["eta"], "readiness_timeout": 30}}, init=[failing], services=[service])


async def endless(*_):
    await asyncio.Event().wait()


def test_run_ends_when_the_work_is_done_whoever_accompanies_it(mock_module):
    stopped = []

    async def companion():
        try:
            await asyncio.wait_for(endless(), 5)
        except asyncio.CancelledError:
            stopped.append("companion")
            raise

    run({"example": {"foo": "bar"}, "profed": {"run": ["example"], "readiness_timeout": 30}}, companions=[companion])

    assert stopped == ["companion"]


def test_run_ends_when_a_companion_fails(fake_components):
    async def failing():
        raise ConnectionError("lost the database")

    fake_components("theta", Theta=endless)

    with raises(ConnectionError, match="lost the database"):
        run({"profed": {"run": ["theta"], "readiness_timeout": 30}}, companions=[endless, failing])


def test_run_goes_on_when_a_companion_has_nothing_left_to_do(fake_components):
    done = []

    async def entry(config, ready):
        ready()
        await asyncio.sleep(0.02)
        done.append("component")

    async def service(readiness):
        await asyncio.sleep(0.04)
        done.append("service")

    async def companion():
        done.append("companion")

    fake_components("iota", Iota=entry)

    run({"profed": {"run": ["iota"], "readiness_timeout": 30}}, services=[service], companions=[companion])

    assert done == ["companion", "component", "service"]

