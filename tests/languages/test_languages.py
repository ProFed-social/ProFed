# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from importlib.resources import files

import pytest

from profed.languages import choices, is_supported, names, supported


def test_supported_is_non_empty():
    assert len(supported()) > 100


def test_supported_contains_common_languages():
    codes = supported()
    assert "en" in codes
    assert "de" in codes
    assert "fr" in codes


def test_supported_contains_regional_variants():
    codes = supported()
    assert "pt-BR" in codes
    assert "zh-CN" in codes


def test_supported_contains_three_letter_codes():
    assert "ast" in supported()


def test_is_supported_true_for_known_tag():
    assert is_supported("en")


def test_is_supported_false_for_unknown_tag():
    assert not is_supported("xx-NONSENSE")


def test_supported_is_cached():
    assert supported() is supported()


def test_every_supported_language_has_a_name():
    assert set(names()) == supported()


@pytest.mark.parametrize("code, name", [("de", "German"),
                                        ("en-GB", "British English"),
                                        ("es-AR", "Spanish (Argentina)"),
                                        ("sr-Latn", "Serbian (Latin)"),
                                        ("zh-YUE", "Cantonese"),
                                        ("cnr", "Montenegrin")])
def test_names_come_from_cldr_or_are_composed(code, name):
    assert names()[code] == name


def test_language_choices_run_alphabetically():
    shown = [choice["name"] for choice in choices()]
    assert shown[:2] == ["Abkhazian", "Afar"] and len(shown) == len(supported())


def test_the_license_of_the_language_names_ships_with_them():
    assert "UNICODE LICENSE V3" in files("profed.languages").joinpath("UNICODE-LICENSE.txt").read_text(encoding="utf-8")

