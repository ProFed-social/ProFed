# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime
from typing import Optional

from profed.core.persistence.base_storage import BaseStorage, init_pool
from profed.core.readiness import NotReady
from profed.identity import account_id as id_from


def account_with_links() -> str:
    return """SELECT
                  account_id,
                  acct,
                  actor_url,
                  account,
                  last_webfinger_at,
                  (SELECT
                       COALESCE(jsonb_object_agg(l.link_url, l.entry), '{}'::jsonb)
                   FROM
                       api.me_link_entry AS l
                   WHERE
                       l.actor_url = known_accounts.actor_url) AS me_links
              FROM
                  api.known_accounts"""


class _Storage(BaseStorage):
    def __init__(self, pool):
        super().__init__(pool)

    async def ensure_schema(self) -> None:
        await self.execute("""CREATE UNLOGGED TABLE IF NOT EXISTS
                              api.known_accounts (actor_url         TEXT        PRIMARY KEY,
                                                  account_id        BIGINT      UNIQUE NOT NULL,
                                                  acct              TEXT        NOT NULL,
                                                  acct_local        TEXT        NOT NULL,
                                                  account           JSONB       NOT NULL,
                                                  last_webfinger_at TIMESTAMPTZ NOT NULL)""")
        await self.execute("CREATE INDEX IF NOT EXISTS known_accounts_acct ON api.known_accounts (acct)")
        await self.execute("CREATE INDEX IF NOT EXISTS known_accounts_acct_local ON api.known_accounts (acct_local)")

    async def upsert(self,
                     account_id: int,
                     acct: str,
                     actor_url: str,
                     account: dict,
                     last_webfinger_at: datetime) -> None:
        await self.execute("""WITH
                                  first_seen AS
                                      (SELECT
                                           CASE
                                               WHEN EXISTS (SELECT
                                                                1
                                                            FROM
                                                                api.known_accounts
                                                            WHERE
                                                                account_id = $1 AND
                                                                actor_url <> $4)
                                               THEN $2::bigint
                                               ELSE $1::bigint
                                           END AS account_id)
                              INSERT INTO
                                  api.known_accounts
                                      (account_id, acct, acct_local, actor_url, account, last_webfinger_at)
                              SELECT
                                  account_id,
                                  $3::text,
                                  split_part($3, '@', 1),
                                  $4::text,
                                  $5::jsonb || jsonb_build_object('id', account_id::text),
                                  $6::timestamptz
                              FROM
                                  first_seen
                              ON CONFLICT (actor_url) DO UPDATE
                                  SET acct              = EXCLUDED.acct,
                                      acct_local        = EXCLUDED.acct_local,
                                      account           = EXCLUDED.account || jsonb_build_object(
                                                              'id',
                                                              known_accounts.account_id::text,
                                                              'created_at',
                                                              COALESCE(known_accounts.account -> 'created_at',
                                                                       EXCLUDED.account -> 'created_at')),
                                      last_webfinger_at = EXCLUDED.last_webfinger_at""",
                           account_id,
                           int(id_from(actor_url)),
                           acct,
                           actor_url,
                           account,
                           last_webfinger_at)

    async def update(self, account_id: int, patch: dict) -> None:
        await self.execute("""UPDATE
                                  api.known_accounts
                              SET
                                  account = account || $2
                              WHERE
                                  account_id = $1""",
                           account_id,
                           patch)

    async def delete(self, account_id: int) -> None:
        await self.execute("""DELETE FROM
                                  api.known_accounts
                              WHERE
                                  account_id = $1""",
                           account_id)

    async def get_by_id(self, account_id: int) -> Optional[dict]:
        return await self.fetch_one(f"""{account_with_links()}
                                        WHERE
                                            account_id = $1""",
                                    account_id)

    async def get_by_acct(self, acct: str) -> Optional[dict]:
        return await self.fetch_one(f"""{account_with_links()}
                                        WHERE
                                            acct = $1 OR
                                            acct_local = $1
                                        ORDER BY
                                            last_webfinger_at DESC
                                        LIMIT 1""",
                                    acct)

    async def get_by_actor_url(self, actor_url: str) -> Optional[dict]:
        return await self.fetch_one(f"""{account_with_links()}
                                        WHERE
                                            actor_url = $1""",
                                    actor_url)

    async def get_by_actor_urls(self, actor_urls: list[str]) -> list[dict]:
        return await self.fetch_all("""SELECT
                                           actor_url,
                                           account
                                       FROM
                                           api.known_accounts
                                       WHERE
                                           actor_url = ANY($1::text[])""",
                                    actor_urls)


_instance: _Storage | None = None


async def init(config: dict) -> None:
    global _instance
    _instance = _Storage(await init_pool(config))


async def storage() -> _Storage:
    if _instance is None:
        raise NotReady("known_accounts storage not initialized")
    return _instance

