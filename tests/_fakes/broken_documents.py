# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import copy
import json


def odd_values():
    def scalars():
        return [None, 17, -1, 2 ** 70, 1.5, True, float("nan"), float("inf")]

    def texts():
        return ["", "word", "a\0b", "\ud800", "2026-13-45T00:00:00Z", "0001-01-01T00:00:00+14:00"]

    def addresses():
        return ["https://", "http://[::1", "https://a.example:99999/", ["https://a.example/1", "https://a.example/2"]]

    def structures():
        return [[], {}, [None], [[]], [17], [{}], {"id": None}, {"id": {}}, {"type": 17}, {"en": "x"}]

    return scalars() + texts() + addresses() + structures()


def paths_in(value, path=()):
    if path:
        yield path

    for key, entry in (value.items()
                       if isinstance(value, dict) else
                       enumerate(value)
                       if isinstance(value, list) else
                       ()):
        yield from paths_in(entry, (*path, key))


def at(document, path):
    for key in path:
        document = document[key]

    return document


def replaced(document, path, value):
    result = copy.deepcopy(document)
    at(result, path[:-1])[path[-1]] = value
    return result


def without(document, path):
    result = copy.deepcopy(document)
    del at(result, path[:-1])[path[-1]]
    return result


def broken(document):
    for path in list(paths_in(document)):
        yield without(document, path)
        yield replaced(document, path, [at(document, path)])

        for value in odd_values():
            yield replaced(document, path, value)


def sent(document) -> bytes:
    return json.dumps(document).encode()

