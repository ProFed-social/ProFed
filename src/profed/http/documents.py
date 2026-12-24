# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import json
from math import isfinite
from typing import Any, Callable


def deepest() -> int:
    return 64


def storable_text(text: str) -> str:
    return text.replace("\0", "").encode("utf-8", "replace").decode()


def storable(value: Any, levels: int) -> Any:
    if levels == 0:
        raise ValueError("the document is nested too deeply")

    return ({storable_text(key): storable(entry, levels - 1) for key, entry in value.items()}
            if isinstance(value, dict) else
            [storable(entry, levels - 1) for entry in value]
            if isinstance(value, list) else
            storable_text(value)
            if isinstance(value, str) else
            None
            if isinstance(value, float) and not isfinite(value) else
            value)


def foreign_document(read: Callable[[], Any]) -> Any:
    try:
        return storable(read(), deepest())
    except RecursionError as error:
        raise ValueError("the document is nested too deeply") from error


def document_in(body: bytes) -> Any:
    return foreign_document(lambda: json.loads(body))


def document_of(response) -> Any:
    return foreign_document(response.json)

