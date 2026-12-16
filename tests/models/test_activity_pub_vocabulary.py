# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import pathlib

from profed.models.activity_pub.vocabulary import public_collection


SOURCE = pathlib.Path(__file__).resolve().parents[2] / "src" / "profed"


def test_the_public_collection_is_the_one_activitystreams_defines():
    assert public_collection() == "https://www.w3.org/ns/activitystreams#Public"


def test_only_the_vocabulary_spells_out_the_public_collection():
    spelled_out = [path.relative_to(SOURCE).as_posix()
                   for path in sorted(SOURCE.rglob("*.py"))
                   if "activitystreams#Public" in path.read_text(encoding="utf-8")]

    assert spelled_out == ["models/activity_pub/vocabulary.py"]

