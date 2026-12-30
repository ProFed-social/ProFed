# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import logging
from typing import Optional, Sequence

from profed.http.client import HttpClient
from profed.http.documents import document_of


logger = logging.getLogger(__name__)


def link_of(value) -> Optional[str]:
    return (value
            if isinstance(value, str) and value else
            value.get("id")
            if isinstance(value, dict) and isinstance(value.get("id"), str) and value.get("id") else
            None)


def links_of(items: list) -> list:
    return [url for url in (link_of(item) for item in items) if url]


def url_of(obj: dict, names: Sequence[str]) -> Optional[str]:
    return next((url for url in (link_of(obj.get(name)) for name in names) if url), None)


def total_of(collection: dict) -> Optional[int]:
    total = collection.get("totalItems")
    return total if isinstance(total, int) and total >= 0 else None


def page_of(document: dict) -> tuple:
    listed = document.get("orderedItems") or document.get("items") or []
    return (listed if isinstance(listed, list) else [], link_of(document.get("next")))


def start_of(collection: dict) -> tuple:
    first = collection.get("first")
    return (page_of(first)
            if isinstance(first, dict) else
            ([], link_of(first))
            if first is not None else
            page_of(collection))


def enough(seen: int, pages: int, total: Optional[int], max_pages: int) -> bool:
    return pages >= max_pages or (total is not None and seen >= total)


def classify(response) -> str:
    return ("succeeded"
            if response.is_success else
            "tombstone"
            if response.status_code == 410 else
            "not_found"
            if response.status_code == 404 else
            "failed")


def retry_hint(response) -> Optional[str]:
    return None if response.is_success else response.headers.get("retry-after")


async def document_at(url: str, **options) -> tuple:
    response = await HttpClient().get(url,
                                      headers={"Accept": "application/activity+json"},
                                      raise_for_status=False,
                                      **options)

    try:
        document = document_of(response) if response.is_success else {}
        return classify(response), document if isinstance(document, dict) else {}, retry_hint(response)
    except ValueError as error:
        logger.warning("could not read %s: %s", url, error)
        return "failed", {}, None

