# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from pathlib import Path

import pytest

from profed.__main__ import standard_components
from profed.core.component_manager import Component
from profed.core.config.component_parser import components_from_raw


def connection() -> dict[str, str]:
    return {"host": "components.example", "port": "5432", "database": "profed", "user": "profed"}


def available_components() -> list[str]:
    return sorted(path.parent.name
                  for path in (Path(__file__).parents[2] / "src" / "profed" / "components").glob("*/__init__.py"))


def test_an_instance_runs_everything_but_the_import():
    assert sorted([*standard_components(), "profile_importer"]) == available_components()


@pytest.mark.parametrize("name", available_components())
def test_a_component_with_tables_inherits_the_database(name):
    settings = components_from_raw({"profed": {"run": name}, "database": connection()}).get(name, {})

    assert not Component(name).using_schemata or connection().items() <= settings.items()

