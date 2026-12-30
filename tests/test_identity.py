# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime, timezone

import pytest

from profed import identity
from profed.identity import status_id, status_id_at

from tests.core.test_config import Cfg


EARLY = datetime(2026, 1, 1, 10, 0, 0, tzinfo=timezone.utc)
LATE = datetime(2026, 1, 1, 11, 0, 0, tzinfo=timezone.utc)


def test_status_id_is_numeric():
    assert status_id(EARLY, 1, own=True).isdigit()


def test_status_id_fits_into_64_bits():
    assert int(status_id(LATE, 2 ** 18 - 1, own=True)) < 2 ** 64


def test_status_id_counts_from_1970():
    assert int(status_id(datetime(1970, 1, 1, 0, 0, 1, tzinfo=timezone.utc), 0, own=False)) == 1000 << 19


def test_status_id_is_a_positive_signed_number_for_five_hundred_years():
    assert int(status_id(datetime(2526, 1, 1, tzinfo=timezone.utc), 2 ** 18 - 1, own=True)) < 2 ** 63


@pytest.mark.parametrize("millisecond", range(120, 130))
def test_status_id_keeps_every_millisecond(millisecond):
    moment = datetime(2026, 12, 30, 10, 11, 12, millisecond * 1000, tzinfo=timezone.utc)

    assert (int(status_id(moment, 7, own=False)) >> 19) % 1000 == millisecond


def test_a_moved_status_id_differs_only_in_its_time():
    assert status_id_at(LATE, status_id(EARLY, 7, own=True)) == status_id(LATE, 7, own=True)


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


def test_the_domain_comes_from_the_web_server_section(tmp_path):
    with Cfg(tmp_path, files=[("config.ini", "[profed]\nrun=api\n[web-server]\ndomain=profed.example\n")]):
        assert identity.domain() == "profed.example"
        assert identity.acct_from_username("christof") == "christof@profed.example"


def test_the_domain_can_be_set_from_the_environment():
    with Cfg(env={"PROFED_PROFED__RUN": "api", "PROFED_WEB_SERVER__DOMAIN": "env.example"}):
        assert identity.domain() == "env.example"


def test_the_account_of_a_local_actor_hangs_on_its_address():
    with Cfg(env={"PROFED_PROFED__RUN": "api", "PROFED_WEB_SERVER__DOMAIN": "profed.example"}):
        assert (identity.account_id_of("https://profed.example/actors/4f2a_", "amce_@profed.example") ==
                identity.account_id_of("https://profed.example/actors/4f2a_", "acme_@profed.example") ==
                identity.account_id("4f2a_@profed.example"))


def test_a_person_keeps_its_account_id():
    with Cfg(env={"PROFED_PROFED__RUN": "api", "PROFED_WEB_SERVER__DOMAIN": "profed.example"}):
        assert (identity.account_id_of("https://profed.example/actors/alice", "alice@profed.example") ==
                identity.account_id("alice@profed.example"))


def test_the_account_of_a_remote_actor_hangs_on_its_acct():
    with Cfg(env={"PROFED_PROFED__RUN": "api", "PROFED_WEB_SERVER__DOMAIN": "profed.example"}):
        assert (identity.account_id_of("https://remote.example/users/17", "bob@remote.example") ==
                identity.account_id("bob@remote.example"))

