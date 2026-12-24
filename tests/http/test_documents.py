# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import json
from unittest.mock import Mock

import pytest

from profed.http.documents import document_in, document_of


def nested(depth):
    return "[" * depth + "]" * depth


def test_a_document_is_read_as_it_is():
    document = {"a": [1, 2.5, True, None, "Zoë"], "b": {}}

    assert document_in(json.dumps(document).encode()) == document


@pytest.mark.parametrize("text, stored", [("a\0b", "ab"),
                                          ("\ud800", "?"),
                                          ("a\ud83d", "a?"),
                                          ("\U0001f600", "\U0001f600")])
def test_what_the_database_cannot_store_is_taken_out(text, stored):
    assert document_in(json.dumps({text: [text]}).encode()) == {stored: [stored]}


@pytest.mark.parametrize("number", ["NaN", "Infinity", "-Infinity", "1e999"])
def test_a_number_that_is_none_becomes_nothing(number):
    assert document_in(f"[{number}]".encode()) == [None]


def test_a_document_may_be_nested_to_a_certain_depth():
    assert document_in(nested(63).encode()) is not None


@pytest.mark.parametrize("depth", [65, 1000, 200_000])
def test_a_document_nested_too_deeply_is_refused(depth):
    with pytest.raises(ValueError, match="nested too deeply"):
        document_in(nested(depth).encode())


def test_nonsense_is_refused():
    with pytest.raises(ValueError):
        document_in(b"{nonsense")


def test_the_answer_of_a_server_is_read_the_same_way():
    assert document_of(Mock(json=Mock(return_value={"a": "x\0"}))) == {"a": "x"}


def test_an_answer_nobody_can_read_is_refused():
    with pytest.raises(ValueError, match="nested too deeply"):
        document_of(Mock(json=Mock(side_effect=RecursionError())))

