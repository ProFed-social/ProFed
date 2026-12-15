# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from profed.components.api.c2s.shared.statuses import hidden, tree
from profed.identity import instance_actor_url


def row(url, parent=None, mastodon_id="1", visible=True, actor=None, created=None, visibility="public"):
    status = {"created_at": created or f"2026-12-01T00:00:{int(mastodon_id):02d}+00:00",
              "visibility": visibility,
              "in_reply_to_id": parent}
    return {"url": url,
            "in_reply_to": parent,
            "visible": visible,
            "mastodon_id": mastodon_id,
            "emitted_at": None,
            "actor_url": (actor or f"https://r/actors/{url}") if visible else None,
            "kind": "content" if visible else None,
            "status": status if visible else None,
            "content": {"mastodon_id": mastodon_id, "url": url, "status": status} if visible else None}


def urls(rows):
    return [entry["url"] for entry in rows]


def test_a_branch_is_finished_before_its_younger_sibling_starts():
    rows = [row("s", mastodon_id="1"), row("a", "s", "2"), row("b", "s", "3"), row("a1", "a", "4")]

    assert urls(tree.depth_first(rows, "s")) == ["a", "a1", "b"]


def test_siblings_come_oldest_first():
    rows = [row("s", mastodon_id="1"), row("late", "s", "9"), row("early", "s", "2")]

    assert urls(tree.depth_first(rows, "s")) == ["early", "late"]


def test_siblings_come_in_the_order_they_were_written_not_the_order_they_arrived():
    rows = [row("s", mastodon_id="1"),
            row("fetched-later", "s", "9", created="2026-11-01T00:00:00+00:00"),
            row("pushed", "s", "2", created="2026-11-02T00:00:00+00:00")]

    assert urls(tree.depth_first(rows, "s")) == ["fetched-later", "pushed"]


def test_the_post_itself_is_not_among_its_descendants():
    assert tree.depth_first([row("s", mastodon_id="1")], "s") == []


def test_a_reply_to_something_outside_the_tree_hangs_below_the_post():
    rows = [row("s", mastodon_id="1"), row("a", "s", "2"), row("stray", "elsewhere", "3")]

    assert urls(tree.depth_first(rows, "s")) == ["a", "stray"]


def test_a_hidden_run_keeps_its_place_as_a_placeholder():
    rows = [row("s", mastodon_id="1"), row("x", "s", "2", visible=False), row("y", "x", "3"), row("z", "s", "4")]

    result = tree.depth_first(rows, "s")

    assert urls(result) == ["x", "y", "z"]
    assert result[0]["content"]["status"]["content"] == hidden.HIDDEN_CONTENT


def test_the_chain_above_keeps_its_order_from_the_top_even_when_a_parent_arrived_later():
    chain = [row("top", mastodon_id="9"), row("mid", "top", "5"), row("s", "mid", "7")]

    assert urls(tree.top_down(chain)) == ["top", "mid", "s"]


def test_a_hidden_link_in_the_chain_stays_in_its_place():
    chain = [row("top", mastodon_id="1"), row("mid", "top", "2", visible=False), row("s", "mid", "3")]

    result = tree.top_down(chain)

    assert urls(result) == ["top", "mid", "s"]
    assert result[1]["in_reply_to"] == "top"


def test_the_chain_falls_into_runs_of_one_author():
    chain = [row("a1", actor="alice", mastodon_id="1"),
             row("a2", "a1", "2", actor="alice"),
             row("b1", "a2", "3", actor="bob"),
             row("c1", "b1", "4", actor="carol"),
             row("c2", "c1", "5", actor="carol")]

    assert [urls(run) for run in tree.runs(chain)] == [["a1", "a2"], ["b1"], ["c1", "c2"]]


def test_a_placeholder_in_the_chain_is_a_run_of_its_own():
    chain = tree.top_down([row("a1", actor="alice", mastodon_id="1"),
                           row("x", "a1", "2", visible=False),
                           row("a2", "x", "3", actor="alice")])

    assert [urls(run) for run in tree.runs(chain)] == [["a1"], ["x"], ["a2"]]


def test_a_placeholder_never_joins_a_post_of_the_instance_itself():
    chain = tree.top_down([row("a1", actor="alice", mastodon_id="1"),
                           row("x", "a1", "2", visible=False),
                           row("i", "x", "3", actor=instance_actor_url())])

    assert [urls(run) for run in tree.runs(chain)] == [["a1"], ["x"], ["i"]]


def centered(rows, threads=(), levels=5, replies=None, top="s"):
    return tree.centered(list(threads), top, rows, levels, replies or {})


def shape(structure):
    return [(urls(unit["parts"]), unit["parent"]["url"], unit["level"]) for unit in structure["replies"]]


def test_the_replies_come_as_units_with_their_parent_and_level():
    rows = [row("s", actor="alice", mastodon_id="1"),
            row("b1", "s", "2", actor="bob"),
            row("b2", "b1", "3", actor="bob"),
            row("c1", "b2", "4", actor="carol"),
            row("d1", "s", "5", actor="dora")]

    assert shape(centered(rows)) == [(["b1", "b2"], "s", 1), (["c1"], "b1", 2), (["d1"], "s", 1)]


def test_the_thread_of_the_center_is_one_unit():
    rows = [row("s", actor="alice", mastodon_id="1"),
            row("s2", "s", "2", actor="alice"),
            row("b1", "s2", "3", actor="bob")]

    structure = centered(rows)

    assert urls(structure["focus"]["parts"]) == ["s", "s2"]
    assert shape(structure) == [(["b1"], "s", 1)]


def test_replies_below_the_levels_are_left_out_but_counted():
    rows = [row("s", actor="alice", mastodon_id="1"),
            row("b1", "s", "2", actor="bob"),
            row("c1", "b1", "3", actor="carol"),
            row("d1", "c1", "4", actor="dora"),
            row("e1", "c1", "5", actor="erik")]

    structure = centered(rows, levels=2)

    assert shape(structure) == [(["b1"], "s", 1), (["c1"], "b1", 2)]
    assert [unit["count"] for unit in structure["replies"]] == [3, 2]


def test_one_level_shows_only_the_direct_replies():
    rows = [row("s", actor="alice", mastodon_id="1"), row("b1", "s", "2", actor="bob"), row("c1", "b1", "3")]

    assert shape(centered(rows, levels=1)) == [(["b1"], "s", 1)]


def test_a_reply_unit_counts_units_not_posts():
    rows = [row("s", actor="alice", mastodon_id="1"),
            row("b1", "s", "2", actor="bob"),
            row("c1", "b1", "3", actor="carol"),
            row("c2", "c1", "4", actor="carol")]

    assert [unit["count"] for unit in centered(rows)["replies"]] == [1, 0]


def test_sibling_units_come_in_the_order_they_were_written():
    rows = [row("s", actor="alice", mastodon_id="1"),
            row("late", "s", "2", actor="bob", created="2026-12-02T00:00:00+00:00"),
            row("early", "s", "3", actor="carol", created="2026-12-01T00:00:00+00:00")]

    assert shape(centered(rows)) == [(["early"], "s", 1), (["late"], "s", 1)]


def test_a_reply_to_an_earlier_part_quotes_that_part():
    rows = [row("s", actor="alice", mastodon_id="1"),
            row("s2", "s", "2", actor="alice"),
            row("b1", "s", "3", actor="bob"),
            row("c1", "s2", "4", actor="carol")]

    assert [unit["quote"]["url"] if unit["quote"] else None for unit in centered(rows)["replies"]] == ["s", None]


def test_a_stray_reply_hangs_below_the_center():
    rows = [row("s", actor="alice", mastodon_id="1"), row("stray", "elsewhere", "2", actor="bob")]

    assert shape(centered(rows)) == [(["stray"], "s", 1)]


def test_a_hidden_run_below_is_a_unit_of_its_own():
    rows = [row("s", actor="alice", mastodon_id="1"),
            row("x", "s", "2", visible=False),
            row("y", "x", "3", actor="alice")]

    structure = centered(rows)

    assert shape(structure) == [(["x"], "s", 1), (["y"], "x", 2)]
    assert structure["replies"][0]["parts"][0]["content"]["status"]["content"] == hidden.HIDDEN_CONTENT


def test_the_threads_above_stand_whole_with_the_quote_of_the_part_they_answer():
    above = [[row("a1", actor="alice", mastodon_id="1"), row("a2", "a1", "2", actor="alice")],
             [row("b1", "a1", "3", actor="bob")]]
    rows = [row("s", "b1", "4", actor="carol")]

    structure = centered(rows, threads=above)

    assert [urls(unit["parts"]) for unit in structure["ancestors"]] == [["a1", "a2"], ["b1"]]
    assert [unit["quote"]["url"] if unit["quote"] else None for unit in structure["ancestors"]] == [None, "a1"]
    assert structure["focus"]["quote"] is None


def test_the_center_quotes_the_earlier_part_it_answers():
    above = [[row("a1", actor="alice", mastodon_id="1"), row("a2", "a1", "2", actor="alice")]]

    structure = centered([row("s", "a1", "3", actor="carol")], threads=above)

    assert structure["focus"]["quote"]["url"] == "a1"


def test_an_ancestor_counts_the_public_replies_off_the_path():
    above = [[row("a1", actor="alice", mastodon_id="1"), row("a2", "a1", "2", actor="alice")]]

    structure = centered([row("s", "a2", "3", actor="carol")], threads=above, replies={"a1": 3, "a2": 2})

    assert structure["ancestors"][0]["others"] == 3


def test_a_path_reply_that_is_not_counted_is_not_taken_off():
    above = [[row("a1", actor="alice", mastodon_id="1")]]

    structure = centered([row("s", "a1", "2", actor="carol", visibility="private")], threads=above, replies={"a1": 2})

    assert structure["ancestors"][0]["others"] == 2


def test_a_count_that_lags_behind_never_goes_below_zero():
    above = [[row("a1", actor="alice", mastodon_id="1")]]

    assert centered([row("s", "a1", "2", actor="carol")], threads=above)["ancestors"][0]["others"] == 0


def test_the_envelope_names_the_posts_by_their_ids():
    above = [[row("a1", actor="alice", mastodon_id="1"), row("a2", "a1", "2", actor="alice")]]
    rows = [row("s", "a1", "3", actor="carol"), row("b1", "s", "4", actor="bob")]

    assert tree.envelope(centered(rows, threads=above, replies={"a1": 3})) == {
        "ancestors": [{"parts": ["1", "2"], "quote": None, "others": 1}],
        "focus": {"parts": ["3"], "quote": "1", "count": 1},
        "replies": [{"parts": ["4"], "parent": "3", "level": 1, "quote": None, "count": 0}],
        "next": None}


def test_the_envelope_carries_the_cursor_to_the_next_page():
    path = [("2026-12-01T00:00:04+00:00", 4)]

    assert tree.position(tree.envelope(centered([row("s", mastodon_id="1")]), path)["next"]) == path


def test_the_center_counts_every_unit_below_it():
    rows = [row("s", actor="alice", mastodon_id="1"),
            row("b1", "s", "2", actor="bob"),
            row("c1", "b1", "3", actor="carol"),
            row("d1", "c1", "4", actor="dora")]

    assert centered(rows, levels=1)["focus"]["count"] == 3


def test_every_reply_carries_its_path_from_the_center():
    rows = [row("s", actor="alice", mastodon_id="1"),
            row("b1", "s", "2", actor="bob"),
            row("c1", "b1", "3", actor="carol")]

    assert [unit["path"] for unit in centered(rows)["replies"]] == [
        [("2026-12-01T00:00:02+00:00", 2)],
        [("2026-12-01T00:00:02+00:00", 2), ("2026-12-01T00:00:03+00:00", 3)]]


def wide(count):
    return [row("s", actor="alice", mastodon_id="1"),
            *(row(f"r{n}", "s", str(n), actor=f"user{n}") for n in range(2, count + 2))]


def test_a_page_holds_twenty_units_and_names_the_last_one_as_cursor():
    replies = centered(wide(25))["replies"]

    shown, following = tree.page(replies, [])

    assert urls(unit["parts"][0] for unit in shown) == [f"r{n}" for n in range(2, 22)]
    assert following == replies[19]["path"]


def test_the_next_page_starts_after_the_cursor():
    replies = centered(wide(25))["replies"]

    shown, following = tree.page(replies, replies[19]["path"])

    assert urls(unit["parts"][0] for unit in shown) == [f"r{n}" for n in range(22, 27)]
    assert following is None


def test_a_page_that_is_exactly_full_has_no_cursor():
    shown, following = tree.page(centered(wide(20))["replies"], [])

    assert len(shown) == 20
    assert following is None


def test_the_next_page_continues_inside_a_subtree_and_climbs_out_of_it():
    rows = [row("s", actor="alice", mastodon_id="1"),
            row("b1", "s", "2", actor="bob"),
            row("c1", "b1", "3", actor="carol"),
            row("c2", "b1", "4", actor="dora"),
            row("d1", "s", "5", actor="erik")]
    replies = centered(rows)["replies"]

    shown, following = tree.page(replies, replies[1]["path"], size=2)

    assert urls(unit["parts"][0] for unit in shown) == ["c2", "d1"]
    assert following is None


def test_a_reply_written_meanwhile_above_the_cursor_does_not_shift_the_next_page():
    replies = centered(wide(25))["replies"]
    cursor = replies[19]["path"]
    grown = centered([*wide(25), row("late", "r3", "90", actor="late")])["replies"]

    assert tree.page(grown, cursor)[0][0]["parts"][0]["url"] == "r22"


def test_a_cursor_comes_back_as_the_path_it_was_made_from():
    path = [("2026-12-01T00:00:02+00:00", 2), ("", 17)]

    assert tree.position(tree.cursor(path)) == path


def test_no_cursor_starts_at_the_beginning():
    assert tree.position("") == []

