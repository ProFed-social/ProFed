# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from typing import NoReturn, Optional

from profed.core.persistence.base_storage import BaseStorage, init_pool
from profed.core.readiness import NotReady


class WebfingerStorage(BaseStorage):
    async def ensure_schema(self) -> None:
        await self.execute("""CREATE UNLOGGED TABLE IF NOT EXISTS api.s2s_webfinger_handles
                                  (handle TEXT PRIMARY KEY,
                                   username TEXT NOT NULL,
                                   current BOOLEAN NOT NULL)""")
        await self.execute("""CREATE INDEX IF NOT EXISTS s2s_webfinger_username ON
                                  api.s2s_webfinger_handles (username)""")

    async def named(self, username: str, handle: str) -> None:
        await self.taken_over(username, handle)
        await self.execute("""UPDATE
                                  api.s2s_webfinger_handles
                              SET
                                  current = FALSE
                              WHERE
                                  username = $1 AND
                                  handle <> $2""",
                           username,
                           handle)
        await self.execute("""INSERT INTO
                                  api.s2s_webfinger_handles
                                      (username, handle, current)
                              VALUES
                                  ($1, $2, TRUE)
                              ON CONFLICT (handle) DO UPDATE
                                  SET username = EXCLUDED.username,
                                      current = TRUE""",
                           username,
                           handle)

    async def taken_over(self, username: str, handle: str) -> None:
        await self.execute("""DELETE FROM
                                  api.s2s_webfinger_handles
                              WHERE
                                  right(handle, length($2) + 1) = '.' || $2 AND
                                  EXISTS (SELECT
                                              1
                                          FROM
                                              api.s2s_webfinger_handles AS former
                                          WHERE
                                              former.handle = $2 AND
                                              former.username <> $1)""",
                           username,
                           handle)

    async def deleted(self, username: str) -> None:
        await self.execute("""DELETE FROM
                                  api.s2s_webfinger_handles
                              WHERE
                                  username = $1""",
                           username)

    async def username_of(self, handle: str) -> Optional[str]:
        row = await self.fetch_one("""SELECT
                                          username
                                      FROM
                                          api.s2s_webfinger_handles
                                      WHERE
                                          handle = $1""",
                                   handle)
        return row["username"] if row is not None else None

    async def handle_of(self, username: str) -> Optional[str]:
        row = await self.fetch_one("""SELECT
                                          handle
                                      FROM
                                          api.s2s_webfinger_handles
                                      WHERE
                                          username = $1 AND
                                          current""",
                                   username)
        return row["handle"] if row is not None else None


def held() -> tuple:
    instance: dict = {}

    def missing() -> NoReturn:
        raise NotReady("s2s webfinger storage not initialized")

    async def init(config: dict) -> None:
        instance["storage"] = WebfingerStorage(await init_pool(config))

    async def storage() -> WebfingerStorage:
        return instance["storage"] if "storage" in instance else missing()

    return init, storage


init, storage = held()

