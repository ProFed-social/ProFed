# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime
from typing import NoReturn, Optional

from profed.core.persistence.base_storage import BaseStorage, init_pool


class AcceptStorage(BaseStorage):
    async def ensure_schema(self) -> None:
        await self.execute("""CREATE UNLOGGED TABLE IF NOT EXISTS accept_handler.requests
                                  (follower TEXT NOT NULL,
                                   following TEXT NOT NULL,
                                   requested_at TIMESTAMPTZ NOT NULL,
                                   PRIMARY KEY (follower, following))""")
        await self.execute("""CREATE UNLOGGED TABLE IF NOT EXISTS accept_handler.accepts
                                  (follower TEXT NOT NULL,
                                   following TEXT NOT NULL,
                                   sequence_id BIGINT NOT NULL,
                                   received_at TIMESTAMPTZ NOT NULL,
                                   PRIMARY KEY (follower, following))""")

    async def requested(self, follower: str, following: str, requested_at: datetime) -> None:
        await self.execute("""INSERT INTO
                                  accept_handler.requests
                                      (follower, following, requested_at)
                              VALUES
                                  ($1, $2, $3)
                              ON CONFLICT (follower, following) DO UPDATE
                                  SET requested_at = EXCLUDED.requested_at""",
                           follower,
                           following,
                           requested_at)

    async def closed(self, follower: str, following: str) -> None:
        await self.execute("""DELETE FROM
                                  accept_handler.requests
                              WHERE
                                  follower = $1 AND
                                  following = $2""",
                           follower,
                           following)

    async def accepted(self, follower: str, following: str, sequence_id: int, received_at: datetime) -> None:
        await self.execute("""INSERT INTO
                                  accept_handler.accepts
                                      (follower, following, sequence_id, received_at)
                              VALUES
                                  ($1, $2, $3, $4)
                              ON CONFLICT (follower, following) DO UPDATE
                                  SET sequence_id = EXCLUDED.sequence_id,
                                      received_at = EXCLUDED.received_at""",
                           follower,
                           following,
                           sequence_id,
                           received_at)

    async def answer(self, follower: str, following: str) -> Optional[int]:
        row = await self.fetch_one("""SELECT
                                          accept.sequence_id
                                      FROM
                                          accept_handler.requests AS request
                                          JOIN accept_handler.accepts AS accept ON
                                              accept.follower = request.follower AND
                                              accept.following = request.following AND
                                              accept.received_at >= request.requested_at
                                      WHERE
                                          request.follower = $1 AND
                                          request.following = $2""",
                                   follower,
                                   following)
        return row["sequence_id"] if row is not None else None


def held() -> tuple:
    instance: dict = {}

    def missing() -> NoReturn:
        raise RuntimeError("accept_handler storage not initialised")

    async def init(config: dict) -> None:
        instance["storage"] = AcceptStorage(await init_pool(config))

    async def storage() -> AcceptStorage:
        return instance["storage"] if "storage" in instance else missing()

    return init, storage


init, storage = held()

