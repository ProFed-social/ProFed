# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import timedelta
from unittest.mock import patch

import pytest

from profed.components.remote_outboxes.config import cfg, parse


@pytest.fixture(autouse=True)
def keep_the_module_config():
    with patch.dict(cfg):
        yield


def test_an_outbox_is_read_after_a_day_of_silence_and_at_least_every_two_weeks():
    parsed = parse({}, {})

    assert (parsed["min_wait"], parsed["max_wait"], parsed["ramp"]) == (timedelta(days=1),
                                                                        timedelta(days=14),
                                                                        timedelta(days=90))


def test_reading_has_its_limits():
    parsed = parse({}, {})

    assert (parsed["lookback"], parsed["max_pages"], parsed["max_bytes"]) == (timedelta(days=30), 100, 8388608)
    assert (parsed["lease"], parsed["sweep_interval"]) == (900.0, 3600.0)


def test_everything_can_be_configured():
    parsed = parse({"min_wait": "60",
                    "max_wait": "600",
                    "ramp_days": "7",
                    "lookback_days": "9",
                    "lease": "30",
                    "max_pages": "20",
                    "max_bytes": "1000",
                    "sweep_interval": "90"},
                   {})

    assert (parsed["min_wait"], parsed["max_wait"], parsed["ramp"], parsed["lookback"]) == (timedelta(seconds=60),
                                                                                            timedelta(seconds=600),
                                                                                            timedelta(days=7),
                                                                                            timedelta(days=9))
    assert (parsed["lease"], parsed["max_pages"], parsed["max_bytes"], parsed["sweep_interval"]) == (30.0,
                                                                                                     20,
                                                                                                     1000,
                                                                                                     90.0)


def test_the_component_reads_the_parsed_values_from_its_own_module():
    parse({"max_pages": "3"}, {})

    assert cfg["max_pages"] == 3

