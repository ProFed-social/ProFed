# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from typing import Optional

from profed.markup import markdown_of
from profed.models.mastodon import Account

from ..preferences.storage import storage as preferences_storage
from .profile import normalized, resume_in


async def credential_account(username: str) -> Account | None:
    def sourced(row: dict, account: Account) -> Account:
        return account.model_copy(update={"source": {"privacy": row["privacy"],
                                                     "sensitive": row["sensitive"],
                                                     "language": row["language"],
                                                     "note": markdown_of(account.note),
                                                     "fields": [{"name": field["name"], "value": field["value"]}
                                                                for field in account.fields],
                                                     "profed_resume": normalized(resume_in(markdown_of,
                                                                                           account.resume.model_dump()
                                                                                           if account.resume else
                                                                                           {})),
                                                     "follow_requests_count": row["follow_requests_count"]}})

    def shaped(row: Optional[dict]) -> Account | None:
        return sourced(row, Account.model_validate(row["payload"])) if row is not None else None

    return shaped(await (await preferences_storage()).get_credentials(username))

