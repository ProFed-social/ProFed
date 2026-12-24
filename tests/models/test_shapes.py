# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pytest

from profed.models.activity_pub.shapes import (actor_shape,
                                               address,
                                               longest_address,
                                               most_entries,
                                               object_shape,
                                               shaped,
                                               webfinger_shape)


def a():
    return "https://a.example/x"


def b():
    return "https://b.example/y"


@pytest.mark.parametrize("value, found", [(a(), a()),
                                          ({"id": a(), "type": "Note"}, a()),
                                          ("tag:a.example,2026:1", "tag:a.example,2026:1"),
                                          ("", None),
                                          (None, None),
                                          (17, None),
                                          ([a()], None),
                                          ({"id": {}}, None),
                                          ("http://[::1", None),
                                          ("https://a.example:99999/x", None),
                                          ("x" * longest_address(), "x" * longest_address()),
                                          ("x" * (longest_address() + 1), None),
                                          ("ä" * (longest_address() - 1), None)])
def test_an_address_is_short_enough_and_can_be_taken_apart(value, found):
    assert address(value) == found


@pytest.mark.parametrize("key, value, found", [("to", a(), [a()]),
                                               ("cc", [a(), {"id": b()}, 17, None, []], [a(), b()]),
                                               ("to", None, []),
                                               ("attributedTo", a(), a()),
                                               ("attributedTo", {"id": a()}, a()),
                                               ("attributedTo", [a(), 17], [a()]),
                                               ("tag", {"name": "#x"}, [{"name": "#x"}]),
                                               ("tag", [{"type": "Hashtag", "name": 17}, "x"], [{"type": "Hashtag"}]),
                                               ("tag", [{"href": []}, {"icon": a()}],
                                                [{}, {"icon": {"type": "Image", "url": a()}}]),
                                               ("attachment",
                                                [{"url": [{"href": a()}, 17], "width": "9", "height": 9}],
                                                [{"url": [{"href": a()}], "height": 9}]),
                                               ("attachment", [{"mediaType": [], "blurhash": 17}], [{}]),
                                               ("attachment", [{"width": True, "height": 2 ** 31}], [{}]),
                                               ("content", "x", "x"),
                                               ("contentMap", {"en": "x", "de": 17}, {"en": "x"}),
                                               ("published", "2026-12-24T00:00:00Z", "2026-12-24T00:00:00Z"),
                                               ("url", {"type": "Link", "href": a()}, {"type": "Link", "href": a()}),
                                               ("type", ["Note", "Article"], "Note"),
                                               ("sensitive", True, True),
                                               ("inReplyTo", [{}, {"id": a(), "content": 17}], {"id": a()}),
                                               ("inReplyTo", a(), a()),
                                               ("object", {"id": a(), "content": 17}, {"id": a()}),
                                               ("object", [17, a()], a()),
                                               ("@context", ["x", 17, {"y": "z"}], ["x", {"y": "z"}]),
                                               ("unheard-of", {"x": [17]}, {"x": [17]})])
def test_a_field_gets_its_form(key, value, found):
    assert shaped({key: value}, object_shape()) == {key: found}


@pytest.mark.parametrize("key, value", [("content", ["x"]),
                                        ("summary", 17),
                                        ("name", None),
                                        ("contentMap", "x"),
                                        ("published", "2026-13-45T00:00:00Z"),
                                        ("published", "0001-01-01T00:00:00+14:00"),
                                        ("updated", 17),
                                        ("updated", "yesterday"),
                                        ("url", 17),
                                        ("type", 17),
                                        ("sensitive", "yes"),
                                        ("inReplyTo", {"content": "x"}),
                                        ("actor", []),
                                        ("object", 17),
                                        ("unheard-of", None)])
def test_what_has_no_usable_form_is_left_out(key, value):
    assert shaped({key: value}, object_shape()) == {}


@pytest.mark.parametrize("key", ["to", "tag", "attachment"])
def test_only_so_many_entries_are_read(key):
    entry = a() if key == "to" else {"name": "x"}

    assert len(shaped({key: [entry] * (most_entries() + 1)}, object_shape())[key]) == most_entries()


@pytest.mark.parametrize("value, found", [({"type": "Image", "url": a()}, {"type": "Image", "url": a()}),
                                          ([{"type": "Image", "url": 17}, {"type": "Image", "url": a()}],
                                           {"type": "Image", "url": a()}),
                                          ({"type": "Image", "url": [{"type": "Link", "href": a()}]},
                                           {"type": "Image", "url": a()}),
                                          (a(), {"type": "Image", "url": a()})])
def test_a_picture_is_an_object_with_an_address(value, found):
    assert shaped({"icon": value}, actor_shape()) == {"icon": found}


@pytest.mark.parametrize("value", [None, 17, {}, {"url": 17}, [], [[]]])
def test_an_actor_may_come_without_a_picture(value):
    assert shaped({"icon": value}, actor_shape()) == {}


def test_the_page_of_an_actor_is_one_address():
    assert shaped({"url": [{"type": "Link", "href": a()}, b()]}, actor_shape()) == {"url": a()}


@pytest.mark.parametrize("value, found", [({"experience": [{"name": "Dev", "technologies": ["C++", 17], "start": 17}]},
                                           {"experience": [{"name": "Dev", "technologies": ["C++"]}]}),
                                          ({"skills": {"name": "Python"}, "hobbies": 17},
                                           {"skills": [{"name": "Python"}]}),
                                          ({"experience": 17}, {"experience": []})])
def test_a_resume_holds_texts(value, found):
    assert shaped({"resume": value}, actor_shape()) == {"resume": found}


@pytest.mark.parametrize("key", ["preferredUsername", "webfinger"])
def test_a_name_that_becomes_part_of_an_address_is_short(key):
    assert shaped({key: "zoe"}, actor_shape()) == {key: "zoe"}
    assert shaped({key: "z" * 1001}, actor_shape()) == {}


def test_a_resume_of_another_form_is_left_out():
    assert shaped({"resume": [17], "manuallyApprovesFollowers": "x"}, actor_shape()) == {}


def test_an_answer_of_webfinger_gets_its_form():
    assert shaped({"subject": ["acct:x"], "aliases": a(), "links": [{"rel": 17, "href": a()}, "x"]},
                  webfinger_shape()) == {"aliases": [a()], "links": [{"href": a()}]}

