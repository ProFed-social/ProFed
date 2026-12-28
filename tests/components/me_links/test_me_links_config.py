# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest
from datetime import timedelta
from unittest.mock import patch
from profed.components.me_links.config import cfg, parse


@pytest.fixture(autouse=True)
def keep_the_module_config():
    with patch.dict(cfg):
        yield


def test_the_waits_have_defaults():
    parsed = parse({}, {})

    assert (parsed["min_wait"], parsed["max_wait"], parsed["ramp"]) == (timedelta(days=1),
                                                                        timedelta(days=30),
                                                                        timedelta(days=90))
    assert (parsed["lease"], parsed["sweep_interval"], parsed["max_bytes"]) == (300.0, 3600.0, 8388608)


def test_the_waits_come_from_the_configuration():
    parsed = parse({"min_wait": "60",
                    "max_wait": "600",
                    "ramp_days": "7",
                    "lease": "30",
                    "sweep_interval": "90",
                    "max_bytes": "1000"},
                   {})

    assert (parsed["min_wait"], parsed["max_wait"], parsed["ramp"]) == (timedelta(seconds=60),
                                                                        timedelta(seconds=600),
                                                                        timedelta(days=7))
    assert (parsed["lease"], parsed["sweep_interval"], parsed["max_bytes"]) == (30.0, 90.0, 1000)


def test_the_component_reads_the_parsed_values_from_its_own_module():
    parse({"min_wait": "60"}, {})

    assert cfg["min_wait"] == timedelta(seconds=60)

