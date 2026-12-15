# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest

from profed.components.client import discussion


def status(id, parent_visible=None):
    return {"id": id, "url": f"https://remote.example/notes/{id}", "pleroma": {"parent_visible": parent_visible}}


def ids(parts):
    return [part["id"] for part in parts]


def context(ancestors=(), descendants=(), above=(), focus=("1",), replies=(), quote=None, count=0, next=None):
    return {"ancestors": [status(id) for id in ancestors],
            "descendants": [status(id) for id in descendants],
            "profed": {"ancestors": list(above),
                       "focus": {"parts": list(focus), "quote": quote, "count": count},
                       "replies": list(replies),
                       "next": next}}


def view(focus, ctx, depth=5):
    return discussion.view(focus, ctx, depth)


def reply(parts, parent, level=1, quote=None, count=0):
    return {"parts": parts, "parent": parent, "level": level, "quote": quote, "count": count}


def shape(nodes):
    return [(ids(node["parts"]), node["count"], shape(node["replies"])) for node in nodes]


def flags(nodes):
    return [(ids(node["parts"]), node["deeper"], flags(node["replies"])) for node in nodes]


def test_a_post_on_its_own_is_the_whole_view():
    result = view(status("1"), context())

    assert ids(result["focus"]["parts"]) == ["1"]
    assert result["focus"]["selected"] == "1"
    assert result["focus"]["quote"] is None
    assert result["ancestors"] == []
    assert result["replies"] == []
    assert result["missing_parent"] is None


def test_the_center_takes_its_parts_from_the_lists_and_marks_the_chosen_one():
    result = view(status("2"), context(ancestors=["1"], descendants=["3"], focus=["1", "2", "3"]))

    assert ids(result["focus"]["parts"]) == ["1", "2", "3"]
    assert result["focus"]["selected"] == "2"


def test_the_ancestors_come_as_the_server_grouped_them():
    above = [{"parts": ["1", "2"], "quote": None, "others": 2}, {"parts": ["3"], "quote": "1", "others": 0}]

    result = view(status("4"), context(ancestors=["1", "2", "3"], above=above, focus=["4"], quote="3"))

    assert [ids(ancestor["parts"]) for ancestor in result["ancestors"]] == [["1", "2"], ["3"]]
    assert [ancestor["others"] for ancestor in result["ancestors"]] == [2, 0]
    assert [ancestor["quote"]["id"] if ancestor["quote"] else None for ancestor in result["ancestors"]] == [None, "1"]
    assert result["focus"]["quote"]["id"] == "3"


def test_the_replies_hang_below_their_parent_unit():
    replies = [reply(["2", "3"], "1", count=1), reply(["4"], "2", level=2), reply(["5"], "1")]

    result = view(status("1"), context(descendants=["2", "3", "4", "5"], replies=replies))

    assert shape(result["replies"]) == [(["2", "3"], 1, [(["4"], 0, [])]), (["5"], 0, [])]


def test_a_reply_brings_the_part_it_quotes():
    replies = [reply(["3"], "1", quote="1")]

    result = view(status("1"), context(descendants=["2", "3"], focus=["1", "2"], replies=replies))

    assert result["replies"][0]["quote"]["id"] == "1"


def test_a_missing_parent_above_the_top_leads_to_the_original():
    ctx = {**context(above=[{"parts": ["1"], "quote": None, "others": 0}], focus=["2"]),
           "ancestors": [status("1", parent_visible=False)]}

    assert view(status("2"), ctx)["missing_parent"] == "https://remote.example/notes/1"


def test_a_missing_parent_of_the_center_itself_leads_to_its_original():
    result = view(status("5", parent_visible=False), context(focus=["5"]))

    assert result["missing_parent"] == "https://remote.example/notes/5"


def test_only_the_top_decides_about_the_missing_parent():
    ctx = {**context(above=[{"parts": ["1"], "quote": None, "others": 0}], focus=["2"]), "ancestors": [status("1")]}

    assert view(status("2", parent_visible=False), ctx)["missing_parent"] is None


@pytest.mark.parametrize("cookie, levels", [(None, 5), ("", 5), ("3", 3), ("1", 2), ("9", 5), ("-3", 5), ("x", 5)])
def test_the_levels_stay_between_two_and_five(cookie, levels):
    assert discussion.levels(cookie) == levels


def test_a_unit_at_the_last_level_asked_for_has_its_answers_still_to_load():
    replies = [reply(["2"], "1", count=2), reply(["3"], "2", level=2, count=1)]

    result = view(status("1"), context(descendants=["2", "3"], replies=replies), depth=2)

    assert flags(result["replies"]) == [(["2"], False, [(["3"], True, [])])]


def test_the_center_brings_the_size_of_everything_below_it():
    assert view(status("1"), context(count=7))["focus"]["count"] == 7


def test_a_later_page_groups_its_units_below_the_parents_they_belong_to():
    replies = [reply(["5"], "4", level=2), reply(["6"], "5", level=3), reply(["7"], "1"), reply(["8"], "1")]

    result = view(status("1"), context(descendants=["5", "6", "7", "8"], replies=replies, next="N"))

    assert [(group["parent"], [ids(node["parts"]) for node in group["nodes"]]) for group in result["groups"]] == [
        ("4", [["5"]]), ("1", [["7"], ["8"]])]
    assert ids(result["groups"][0]["nodes"][0]["replies"][0]["parts"]) == ["6"]
    assert result["next"] == "N"


def test_what_is_left_counts_everything_neither_shown_nor_waiting_behind_a_marker():
    replies = [reply(["2"], "1", count=1), reply(["3"], "2", level=2, count=4)]

    result = view(status("1"), context(descendants=["2", "3"], replies=replies, count=9), depth=2)

    assert result["rest"] == 3

