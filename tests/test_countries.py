# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from importlib.resources import files

import pytest

from profed.countries import choices, is_known, names


def test_every_iso_country_and_kosovo_has_a_name():
    assert (len(names()), names()["XK"]) == (250, "Kosovo")


@pytest.mark.parametrize("code, name", [("CH", "Switzerland"),
                                        ("DE", "Germany"),
                                        ("TW", "Taiwan"),
                                        ("CI", "Côte d’Ivoire")])
def test_the_names_are_the_everyday_english_ones(code, name):
    assert names()[code] == name


@pytest.mark.parametrize("code, known", [("CH", True),
                                         ("XK", True),
                                         ("Switzerland", False),
                                         ("ch", False),
                                         ("", False)])
def test_only_codes_are_known(code, known):
    assert is_known(code) is known


def test_choices_run_alphabetically_ignoring_accents():
    assert [choice["code"] for choice in choices()[:3]] == ["AF", "AX", "AL"]


def test_every_choice_has_code_and_name():
    assert all(set(choice) == {"code", "name"} and choice["name"] == names()[choice["code"]] for choice in choices())


def test_the_license_of_the_names_ships_with_them():
    assert "UNICODE LICENSE V3" in files("profed.countries").joinpath("UNICODE-LICENSE.txt").read_text(encoding="utf-8")

