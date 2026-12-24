# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import re

import pytest

from profed.handles import (is_marked_as_organization,
                            is_organization_handle,
                            moderation_handle,
                            new_organization_id,
                            organization_handle,
                            segments_of,
                            valid_segment)


@pytest.mark.parametrize("segment", ["amce", "press", "r2-d2", "human_resources", "a", "x9"])
def test_valid_segments(segment):
    assert valid_segment(segment)


@pytest.mark.parametrize("segment", ["", "Amce", "-amce", "amce-", "amce_", "_amce", "press.amce", "café", "a b"])
def test_invalid_segments(segment):
    assert not valid_segment(segment)


def test_a_root_organization_carries_the_marker():
    assert organization_handle("amce") == "amce_"


def test_a_suborganization_puts_its_segment_in_front_of_its_parent():
    assert organization_handle("press", "amce_") == "press.amce_"


def test_the_hierarchy_grows_to_the_left():
    assert organization_handle("de", organization_handle("press", "amce_")) == "de.press.amce_"


@pytest.mark.parametrize("handle", ["amce_", "press.amce_", "mod_"])
def test_organizations_end_with_the_marker(handle):
    assert is_organization_handle(handle)


@pytest.mark.parametrize("handle", ["christof", "christof.donat", "", "_"])
def test_users_do_not(handle):
    assert not is_organization_handle(handle)


@pytest.mark.parametrize("name", ["amce_", "_", "christof_", "foo-_"])
def test_every_name_with_the_marker_is_kept_from_users(name):
    assert is_marked_as_organization(name)


@pytest.mark.parametrize("name", ["christof", "christof.donat", "_christof", ""])
def test_names_without_the_marker_are_free_for_users(name):
    assert not is_marked_as_organization(name)


def test_the_moderators_have_their_own_handle():
    assert moderation_handle() == "mod_"


def test_the_id_of_an_organization_is_kept_from_users():
    assert is_marked_as_organization(new_organization_id())


def test_no_two_organizations_share_an_id():
    assert len({new_organization_id() for _ in range(100)}) == 100


def test_the_id_of_an_organization_fits_into_an_address():
    assert re.fullmatch(r"[0-9a-f]{32}_", new_organization_id())


@pytest.mark.parametrize("handle, segments", [("amce_", ["amce"]),
                                              ("press.amce_", ["amce", "press"]),
                                              ("web.press.big_co_", ["big_co", "press", "web"])])
def test_the_parts_of_a_handle_start_at_the_root(handle, segments):
    assert segments_of(handle) == segments

