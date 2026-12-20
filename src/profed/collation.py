# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from unicodedata import combining, normalize


def folded(text: str) -> str:
    return "".join(character for character in normalize("NFKD", text) if not combining(character)).casefold()


def alphabetical(names: dict[str, str]) -> list[dict]:
    return [{"code": code, "name": name} for code, name in sorted(names.items(), key=lambda item: folded(item[1]))]

