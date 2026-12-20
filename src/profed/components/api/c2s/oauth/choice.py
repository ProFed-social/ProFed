# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later


def choice_key(choice: str) -> str:
    return f"api:oauth:choice:{choice}"


def choice_page() -> str:
    return "/sign-in-as"

