# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest

from profed.industries import is_known, titles


def test_the_classification_has_every_level_of_isic_rev_5():
    codes = titles()

    assert ((sum(1 for code in codes if code.isalpha()),
             sum(1 for code in codes if code.isdigit() and len(code) == 2),
             sum(1 for code in codes if code.isdigit() and len(code) == 3),
             sum(1 for code in codes if code.isdigit() and len(code) == 4)) ==
            (22, 87, 258, 463))


def test_a_code_carries_its_title():
    assert titles()["6219"] == "Other computer programming activities"


def test_titles_lose_the_padding_of_the_source():
    assert titles()["6120"] == ("Telecommunication reselling activities and intermediation service activities for "
                                "telecommunication")


@pytest.mark.parametrize("code", ["C", "014", "62", "6219"])
def test_every_level_is_known(code):
    assert is_known(code)


@pytest.mark.parametrize("code", ["", "Z", "6201", "ISIC Rev 5 Code", "c"])
def test_anything_else_is_unknown(code):
    assert not is_known(code)

