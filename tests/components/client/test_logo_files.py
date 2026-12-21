# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import re
import xml.etree.ElementTree as ElementTree
from pathlib import Path

import pytest

from profed.components.client import templating
from profed.logos import keys


def folder() -> Path:
    return Path(templating.__file__).parent / "static" / "logos"


def drawings() -> list[Path]:
    return sorted(folder().glob("*.svg"))


def listed() -> str:
    return (folder() / "LICENSES.md").read_text(encoding="utf-8")


def local(name: str) -> str:
    return name.rsplit("}", 1)[-1]


def rows() -> list[str]:
    return re.findall(r"^\| `([^`]+)` \|", listed(), re.MULTILINE)


def noticed() -> list[str]:
    return re.findall(r"^\| `([^`]+)` \|.*\| [^|]*notice below \|[^|]*\|$", listed(), re.MULTILINE)


def test_every_logo_has_a_file():
    assert sorted(set(keys()) - {path.stem for path in drawings()}) == []


def test_every_file_is_a_logo():
    assert sorted({path.stem for path in drawings()} - set(keys())) == []


@pytest.mark.parametrize("path", drawings(), ids=lambda path: path.name)
def test_every_file_names_its_license(path):
    assert re.search(rf"^\| `{re.escape(path.name)}` \|.*\|.*\|", listed(), re.MULTILINE)


def test_every_file_is_listed_once():
    assert sorted({name for name in rows() if rows().count(name) > 1}) == []


def test_every_listed_file_exists():
    assert sorted(set(rows()) - {path.name for path in drawings()}) == []


def test_files_with_a_notice_are_listed():
    assert noticed() == ["hubzilla.svg", "iceshrimp.svg"]


@pytest.mark.parametrize("name", noticed())
def test_every_promised_notice_is_there(name):
    assert re.search(rf"^### .* notice for `{re.escape(name)}`\n\nCopyright ", listed(), re.MULTILINE)


@pytest.mark.parametrize("path", drawings(), ids=lambda path: path.name)
def test_no_file_runs_or_loads_anything(path):
    text = path.read_text(encoding="utf-8")
    root = ElementTree.fromstring(re.sub(r"<!DOCTYPE[^>]*>", "", text))
    attributes = [(local(name), value) for element in root.iter() for name, value in element.attrib.items()]

    assert ("<script" not in text.lower() and
            "foreignobject" not in text.lower() and
            not [name for name, value in attributes if re.fullmatch(r"on[a-z]+", name.lower())] and
            not [value for name, value in attributes if name == "href" and not value.startswith("#")] and
            not re.search(r"url\((?!#)", text))

