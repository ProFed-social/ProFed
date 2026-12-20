# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest

from profed.industries import is_known, path_to, titles, tree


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


def count(nodes: list[dict]) -> int:
    return sum(1 + count(node["children"]) for node in nodes)


def test_the_tree_starts_with_the_sections():
    assert [node["code"] for node in tree()] == [chr(letter) for letter in range(ord("A"), ord("V") + 1)]


def test_the_tree_holds_every_code_once():
    assert count(tree()) == len(titles())


def test_a_division_lies_in_the_section_before_it():
    [information] = [node for node in tree() if node["code"] == "K"]

    assert [node["code"] for node in information["children"]] == ["61", "62", "63"]


def test_groups_and_classes_lie_below_their_prefix():
    [information] = [node for node in tree() if node["code"] == "K"]
    [programming] = [node for node in information["children"] if node["code"] == "62"]

    groups = [(group["code"], [leaf["code"] for leaf in group["children"]]) for group in programming["children"]]

    assert groups == [("621", ["6211", "6219"]), ("622", ["6220"]), ("629", ["6290"])]


def test_a_node_carries_its_title():
    assert tree()[0]["title"] == "Agriculture, forestry and fishing"


@pytest.mark.parametrize("code, path", [("6211", ["K", "62", "621", "6211"]),
                                        ("K", ["K"]),
                                        ("014", ["A", "01", "014"]),
                                        ("6201", []),
                                        (None, [])])
def test_the_path_leads_from_the_section_down(code, path):
    assert path_to(code) == path

