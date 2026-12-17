# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import logging
from typing import Optional
from profed.components.api.c2s.shared.known_accounts.service import lookup_by_acct
from profed.models.mastodon import Account


logger = logging.getLogger(__name__)


async def resolve(q: str,
                  resolve: bool = False,
                  limit: int = 20,
                  viewer: Optional[str] = None) -> dict[str, list[Account]]:
    def build_response(account):
        return {"accounts": [account]} if account is not None else {}

    return {} if "@" not in q or not resolve else build_response(await lookup_by_acct(q.lstrip("@")))

