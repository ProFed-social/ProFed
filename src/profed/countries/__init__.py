# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from functools import cache
from importlib.resources import files

from profed.collation import alphabetical


@cache
def names() -> dict[str, str]:
    return dict(line.split("\t", 1)
                for line in files(__package__).joinpath("names").read_text(encoding="utf-8").splitlines()
                if line.strip())


def is_known(code: str) -> bool:
    return code in names()


@cache
def sorted_choices() -> tuple[dict, ...]:
    return tuple(alphabetical(names()))


def choices() -> list[dict]:
    return list(sorted_choices())

