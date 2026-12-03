# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime, timezone

from profed import identity
from profed.identity import status_id

from tests.core.test_config import Cfg


EARLY = datetime(2026, 1, 1, 10, 0, 0, tzinfo=timezone.utc)
LATE = datetime(2026, 1, 1, 11, 0, 0, tzinfo=timezone.utc)


def test_status_id_is_numeric():
    assert status_id(EARLY, 1, own=True).isdigit()


def test_status_id_fits_into_64_bits():
    assert int(status_id(LATE, 2 ** 18 - 1, own=True)) < 2 ** 64


def test_status_id_sorts_by_time_across_origins():
    own_late = int(status_id(LATE, 1000, own=True))
    incoming_early = int(status_id(EARLY, 1, own=False))

    assert own_late > incoming_early


def test_status_id_sorts_by_sequence_within_one_millisecond():
    first = int(status_id(EARLY, 7, own=True))
    second = int(status_id(EARLY, 8, own=True))

    assert second > first


def test_status_id_distinguishes_origins_on_equal_time_and_sequence():
    assert status_id(EARLY, 7, own=True) != status_id(EARLY, 7, own=False)


def test_status_id_is_deterministic():
    assert status_id(EARLY, 7, own=True) == status_id(EARLY, 7, own=True)



def test_the_domain_comes_from_the_web_server_section(tmp_path, monkeypatch):
    with Cfg(tmp_path, files=[("config.ini", "[profed]\nrun=api\n[web-server]\ndomain=profed.example\n")]):
        monkeypatch.setattr(identity, "domain", identity._make_domain())

        assert identity.domain() == "profed.example"
        assert identity.acct_from_username("christof") == "christof@profed.example"


def test_the_domain_can_be_set_from_the_environment(monkeypatch):
    with Cfg(env={"PROFED_PROFED__RUN": "api", "PROFED_WEB_SERVER__DOMAIN": "env.example"}):
        monkeypatch.setattr(identity, "domain", identity._make_domain())

        assert identity.domain() == "env.example"
