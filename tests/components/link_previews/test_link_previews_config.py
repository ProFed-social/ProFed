# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest
from datetime import timedelta
from unittest.mock import patch
from profed.components.link_previews.config import cfg, parse


@pytest.fixture(autouse=True)
def keep_the_module_config():
    with patch.dict(cfg):
        yield


def a_database() -> dict:
    return {"host": "db.test", "password": "secret"}


def test_the_waiting_times_become_durations():
    parsed = parse({}, a_database())

    assert parsed["min_wait"] == timedelta(hours=1)
    assert parsed["max_wait"] == timedelta(days=30)
    assert parsed["ramp"] == timedelta(days=180)
    assert parsed["absent_wait"] == timedelta(days=1)
    assert parsed["claim_timeout"] == timedelta(minutes=5)


def test_a_card_is_looked_at_again_sooner_than_a_profile_page():
    parsed = parse({}, a_database())

    assert parsed["min_wait"] < timedelta(days=1)
    assert parsed["ramp"] > timedelta(days=90)


def test_a_tombstone_lasts_longer_than_a_fresh_card():
    parsed = parse({}, a_database())

    assert parsed["absent_wait"] > parsed["min_wait"]


def test_every_waiting_time_can_be_configured_in_seconds():
    parsed = parse({"min_wait": "60",
                    "max_wait": "600",
                    "ramp_days": "7",
                    "absent_wait": "120",
                    "claim_timeout": "30",
                    "give_up_after": "2",
                    "sweep_interval": "90"},
                   a_database())

    assert parsed["min_wait"] == timedelta(seconds=60)
    assert parsed["max_wait"] == timedelta(seconds=600)
    assert parsed["ramp"] == timedelta(days=7)
    assert parsed["absent_wait"] == timedelta(seconds=120)
    assert parsed["claim_timeout"] == timedelta(seconds=30)
    assert (parsed["give_up_after"], parsed["sweep_interval"]) == (2, 90.0)


def test_the_known_refusers_are_there_without_configuration():
    parsed = parse({}, a_database())

    assert parsed["oembed_endpoints"]["youtube.com"] == "https://www.youtube.com/oembed"
    assert set(parsed["oembed_endpoints"]) >= {"youtube.com", "youtu.be", "vimeo.com", "soundcloud.com"}
    assert parsed["embed_hosts"]["www.youtube.com"] == "www.youtube-nocookie.com"


def test_an_operator_can_add_a_refuser_without_losing_the_known_ones():
    parsed = parse({"oembed_endpoints": {"neu.test": "https://neu.test/oembed"}}, a_database())

    assert parsed["oembed_endpoints"]["neu.test"] == "https://neu.test/oembed"
    assert "youtube.com" in parsed["oembed_endpoints"]


def test_an_operator_can_correct_a_known_refuser():
    parsed = parse({"oembed_endpoints": {"vimeo.com": "https://vimeo.test/o"}}, a_database())

    assert parsed["oembed_endpoints"]["vimeo.com"] == "https://vimeo.test/o"


def test_the_database_defaults_are_filled_in():
    parsed = parse({}, a_database())

    assert (parsed["host"], parsed["password"], parsed["database"]) == ("db.test", "secret", "profed")


def test_the_component_reads_the_parsed_values_from_its_own_module():
    parse({"min_wait": "60"}, a_database())

    assert cfg["min_wait"] == timedelta(seconds=60)

