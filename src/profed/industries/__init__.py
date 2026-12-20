# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import csv
from functools import cache
from importlib.resources import files
from itertools import accumulate
from typing import Optional


@cache
def titles() -> dict[str, str]:
    rows = csv.reader(files(__package__).joinpath("isic-rev5.csv").read_text(encoding="utf-8").splitlines())
    return {code: title for code, title in list(rows)[1:]}


def is_known(code: str) -> bool:
    return code in titles()


@cache
def sections() -> dict[str, str]:
    return dict(zip(titles(), accumulate(titles(), lambda section, code: code if code.isalpha() else section)))


def parent_of(code: str) -> Optional[str]:
    return None if code.isalpha() else sections()[code] if len(code) == 2 else code[:-1]


@cache
def children() -> dict[Optional[str], tuple[str, ...]]:
    return {parent: tuple(code for code in titles() if parent_of(code) == parent) for parent in (None, *titles())}


def tree() -> list[dict]:
    def below(parent: Optional[str]) -> list[dict]:
        return [{"code": code, "title": titles()[code], "children": below(code)} for code in children()[parent]]

    return below(None)


def path_to(code: Optional[str]) -> list[str]:
    return [] if code is None or not is_known(code) else [*path_to(parent_of(code)), code]

