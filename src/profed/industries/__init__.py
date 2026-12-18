# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import csv
from functools import cache
from importlib.resources import files


@cache
def titles() -> dict[str, str]:
    rows = csv.reader(files(__package__).joinpath("isic-rev5.csv").read_text(encoding="utf-8").splitlines())
    return {code: title for code, title in list(rows)[1:]}


def is_known(code: str) -> bool:
    return code in titles()

