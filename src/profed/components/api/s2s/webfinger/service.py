# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import re
from typing import Optional

from profed.identity import (acct_from_username,
                             actor_url_from_username,
                             domain,
                             instance_actor_url,
                             username_from_acct)

from . import storage


def instance_acct() -> str:
    return f"{domain()}@{domain()}"


async def resolve_actor_url(acct: str) -> Optional[str]:
    def addressed(username: Optional[str]) -> Optional[str]:
        return actor_url_from_username(username) if username is not None else None

    return (instance_actor_url()
            if acct == instance_acct() else
            addressed(await (await storage.storage()).username_of(username_from_acct(acct))))


async def resolve_acct_from_actor_url(actor_url: str) -> Optional[str]:
    def named(handle: Optional[str]) -> Optional[str]:
        return acct_from_username(handle) if handle is not None else None

    async def found(match: Optional[re.Match]) -> Optional[str]:
        return named(await (await storage.storage()).handle_of(match[1])) if match is not None else None

    return (instance_acct()
            if actor_url.rstrip("/") == instance_actor_url() else
            await found(re.fullmatch(rf"https?://{re.escape(domain())}/actors/([^/?#]+)/?", actor_url)))

