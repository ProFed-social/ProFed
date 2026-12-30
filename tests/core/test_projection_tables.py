# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import ast
import pathlib
import pytest
import re


SOURCE = pathlib.Path(__file__).resolve().parents[2] / "src" / "profed"

CREATE = re.compile(r"CREATE\s+(UNLOGGED\s+)?TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?([\w.{}'\[\]]+)", re.S)


def _schemata():
    def listed(node):
        return (node.value.elts
                if isinstance(node, ast.Assign) and isinstance(node.value, ast.List) and
                any(getattr(target, "id", "") == "using_schemata" for target in node.targets) else
                [])

    def declared(path):
        return [element.value
                for node in ast.parse(path.read_text()).body
                for element in listed(node)
                if isinstance(element, ast.Constant)]

    return {schema for path in SOURCE.rglob("__init__.py") for schema in declared(path)}


def _tables():
    return [(str(path.relative_to(SOURCE)), match.group(2), bool(match.group(1)))
            for path in sorted(SOURCE.rglob("*.py"))
            for match in CREATE.finditer(path.read_text())]


def schema_of(name):
    return name.split(".")[0]


def given_by_a_component(path, name):
    return schema_of(name).startswith("{") and not path.startswith("core/")


def _projection(path, name):
    return schema_of(name) in _schemata() or given_by_a_component(path, name)


def test_the_components_declare_the_schemata_they_throw_away():
    assert len(_schemata()) > 10


def test_every_table_names_the_schema_it_belongs_to():
    assert all("." in name or name.startswith("{") for _, name, _ in _tables())


@pytest.mark.parametrize("path,name,unlogged", [case for case in _tables() if _projection(case[0], case[1])])
def test_a_projection_table_is_unlogged(path, name, unlogged):
    assert unlogged, \
        f"{name} in {path} lives in a schema that reset_schemata drops at every start, so it must be UNLOGGED"


@pytest.mark.parametrize("path,name,unlogged", [case for case in _tables() if not _projection(case[0], case[1])])
def test_a_table_that_outlives_a_restart_is_logged(path, name, unlogged):
    assert not unlogged, \
        f"{name} in {path} is not rebuilt from a topic at every start, so it must stay logged"


def test_a_schema_given_by_a_component_is_a_projection():
    assert [name for path, name, _ in _tables() if given_by_a_component(path, name)] == [
        "{self.schema}.edges",
        "{self.schema}.statuses",
        "{self.schema}.claim",
        "{self.schema}.organization_offers",
        "{self.schema}.server_software"]


def test_the_schemata_the_counting_tables_are_given_are_thrown_away():
    assert {"person_account", "organization_account"} <= _schemata()


def test_the_schemata_the_claim_tables_are_given_are_thrown_away():
    assert {"known_servers", "link_previews", "me_links", "reaction_collections", "remote_outboxes"} <= _schemata()


def test_the_schemata_the_server_software_tables_are_given_are_thrown_away():
    assert {"api", "delivery_distributor"} <= _schemata()


def test_the_schemata_the_organization_trees_are_given_are_thrown_away():
    assert {"api", "organization_actor"} <= _schemata()

