# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import ast
import pathlib
import pytest


COMPONENTS = pathlib.Path(__file__).resolve().parents[2] / "src" / "profed" / "components"


def _component_files():
    return sorted(path.parent.name for path in COMPONENTS.glob("*/storage.py"))


def _components():
    return sorted(path.parent.name for path in COMPONENTS.glob("*/__init__.py"))


def _entry(component):
    name = "".join(part.capitalize() for part in component.split("_"))
    tree = ast.parse((COMPONENTS / component / "__init__.py").read_text())
    entry = next((node
                  for node in tree.body
                  if isinstance(node, (ast.AsyncFunctionDef, ast.FunctionDef)) and node.name == name),
                 None)

    assert entry is not None, f"{component} has no entry function the component manager could start"

    return entry


@pytest.mark.parametrize("component", _components())
def test_a_component_entry_takes_a_readiness_reporter(component):
    assert [argument.arg for argument in _entry(component).args.args] == ["config", "ready"], \
        f"{component} does not take the readiness reporter, so the component manager cannot start it"


@pytest.mark.parametrize("component", _components())
def test_a_component_entry_reports_when_it_is_ready(component):
    assert any(isinstance(node, ast.Call) and getattr(node.func, "id", None) == "ready"
               for node in ast.walk(_entry(component))), \
        f"{component} never calls ready(), so the web service would never begin to serve"


@pytest.mark.parametrize("component", _component_files())
def test_a_component_with_a_storage_creates_its_schema(component):
    sources = [path.read_text() for path in (COMPONENTS / component).glob("*.py")]

    assert any("ensure_schema" in source for source in sources), \
        f"{component} never calls ensure_schema"

