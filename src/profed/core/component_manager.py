# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later


import asyncio
from collections.abc import Iterable
import importlib

from profed.core.persistence.schemata import reset_schemata
from profed.core.readiness import Readiness, Ready
from profed.core.util import extract_component_names


class ComponentError(Exception):
    pass


class Component:
    def __init__(self, name: str):
        self.name = name
        self.entry = None
        try:
            mod = importlib.import_module(f"profed.components.{self.name}")
            self.entry = getattr(mod, "".join(n.capitalize() for n in self.name.split("_")))
            self.using_schemata = getattr(mod, "using_schemata", [])
        except Exception as e:
            raise ComponentError(f"Error in component {self.name}: {e}")

    async def __call__(self, cfg, ready: Ready) -> None:
        await reset_schemata(self.using_schemata, cfg)

        if self.entry is None:
            ready()
        else:
            await (self.entry(cfg, ready))


async def finished(work: asyncio.Future, companions: Iterable[asyncio.Future]) -> None:
    waiting = {work, *companions}

    while work in waiting:
        done, waiting = await asyncio.wait(waiting, return_when=asyncio.FIRST_COMPLETED)
        for ended in done:
            ended.result()


def run(config, init=None, services=None, companions=None):
    async def main():
        await asyncio.gather(*(fn() for fn in (init or [])))

        components = [Component(name) for name in extract_component_names(config["profed"]["run"])]
        readiness = Readiness(component.name for component in components)
        accompanying = [asyncio.create_task(readiness.watch(config["profed"]["readiness_timeout"])),
                        *(asyncio.create_task(companion()) for companion in (companions or []))]
        work = asyncio.gather(*(component(config.get(component.name, {}), readiness.reporter(component.name))
                                for component in components),
                              *(service(readiness) for service in (services or [])))

        try:
            await finished(work, accompanying)
        finally:
            for task in (work, *accompanying):
                task.cancel()
            await asyncio.gather(work, *accompanying, return_exceptions=True)

    asyncio.run(main())


def collect_component_hooks(component_names, hook):
    def component_module(name):
        try:
            return importlib.import_module(f"profed.components.{name}")
        except Exception as e:
            raise ComponentError(f"Error in component {name}: {e}")

    return {name: fn
            for name, fn in ((name, getattr(component_module(name), hook, None))
                             for name in extract_component_names(component_names))
            if fn is not None}

