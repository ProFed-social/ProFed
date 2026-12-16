# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import sys
from types import ModuleType

from pytest import fixture, mark

from _fakes import configured

import profed.core.message_bus as message_bus


@fixture
def mock_module():
    mod = ModuleType("profed.core.message_bus.example")
    sys.modules["profed.core.message_bus.example"] = mod
    exec("async def init(cfg, topics):\n" "    return cfg\n", mod.__dict__)


@mark.asyncio
async def test_message_bus_instantiation(mock_module):
    with configured({"message_bus": {"type": "example"}, "profed": {"run": ""}}):
        message_bus._instance = None
        await (await message_bus.init_message_bus([]))

        bus = message_bus.message_bus()

        assert type(bus) is dict
        assert bus["type"] == "example"


def test_message_bus_fail_without_init(mock_module):
    with configured({"message_bus": {"type": "example"}, "profed": {"run": ""}}):
        message_bus._instance = None

        try:
            message_bus.message_bus()
            assert False, "expected RuntimeError - got no Exception"
        except RuntimeError:
            pass
        except Exception as e:
            assert False, f"expected RuntimeError - got different Exception: {e}"


@mark.asyncio
async def test_database_section_is_passed_to_message_bus(mock_module):
    with configured({"message_bus": {"type": "example"},
                     "database":    {"host": "db.example.com",
                                     "port": "5432",
                                     "database": "mydb",
                                     "user": "u",
                                     "password": "p"},
                     "profed":      {"run": ""}}):
        message_bus._instance = None
        await (await message_bus.init_message_bus([]))
        bus = message_bus.message_bus()
        assert bus["host"] == "db.example.com"
        assert bus["database"] == "mydb"
        assert bus["password"] == "p"


@mark.asyncio
async def test_message_bus_section_overrides_database_section(mock_module):
    with configured({"message_bus": {"type": "example",
                                     "host": "bus-specific-host"},
                     "database":    {"host": "db.example.com",
                                     "port": "5432",
                                     "database": "mydb",
                                     "user": "u",
                                     "password": "p"},
                     "profed":      {"run": ""}}):
        message_bus._instance = None
        await (await message_bus.init_message_bus([]))
        bus = message_bus.message_bus()
        assert bus["host"] == "bus-specific-host"
        assert bus["database"] == "mydb"


@mark.asyncio
async def test_no_database_section_leaves_message_bus_config_unchanged(mock_module):
    with configured({"message_bus": {"type": "example", "host": "myhost"}, "profed":      {"run": ""}}):
        message_bus._instance = None
        await (await message_bus.init_message_bus([]))
        bus = message_bus.message_bus()
        assert bus["host"] == "myhost"
        assert bus["password"] is None

