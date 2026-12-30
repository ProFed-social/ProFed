# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime, timedelta
from typing import Awaitable, Callable, Optional
import asyncpg
from profed.core.persistence.base_storage import BaseStorage
from profed.core.persistence.projections import build_projection, with_emitted_at
from profed.topics.common import resolution_states
from profed.util import noop


class ClaimStorage(BaseStorage):
    def __init__(self, pool: asyncpg.Pool, schema: str, table: str, column: str, deadline: str = "c.next_due_at"):
        super().__init__(pool)
        self.schema = schema
        self.table = table
        self.column = column
        self.deadline = deadline

    async def ensure_claims(self) -> None:
        await self.execute(f"""CREATE UNLOGGED TABLE IF NOT EXISTS {self.schema}.claim
                                   (object_id TEXT NOT NULL,
                                    cycle INTEGER NOT NULL,
                                    attempt INTEGER NOT NULL,
                                    state TEXT NOT NULL,
                                    first_attempt_at TIMESTAMPTZ,
                                    attempted_at TIMESTAMPTZ,
                                    settled_at TIMESTAMPTZ,
                                    next_due_at TIMESTAMPTZ,
                                    PRIMARY KEY (object_id))""")
        await self.execute(f"""CREATE INDEX IF NOT EXISTS claim_due ON {self.schema}.claim (next_due_at)""")

    async def record_resolution(self,
                                object_id: str,
                                cycle: int,
                                attempt: int,
                                state: str,
                                logged_at: datetime,
                                next_due_at: Optional[datetime]) -> None:
        await self.execute(f"""INSERT INTO
                                   {self.schema}.claim
                                       (object_id,
                                        cycle,
                                        attempt,
                                        state,
                                        first_attempt_at,
                                        attempted_at,
                                        settled_at,
                                        next_due_at)
                               VALUES
                                   ($1,
                                    $2,
                                    $3,
                                    $4,
                                    CASE WHEN $4 = 'attempting' THEN $5::timestamptz END,
                                    CASE WHEN $4 = 'attempting' THEN $5::timestamptz END,
                                    CASE WHEN $4 <> 'attempting' THEN $5::timestamptz END,
                                    $6::timestamptz)
                               ON CONFLICT (object_id) DO UPDATE
                                   SET
                                       cycle = EXCLUDED.cycle,
                                       attempt = EXCLUDED.attempt,
                                       state = EXCLUDED.state,
                                       first_attempt_at =
                                           COALESCE(CASE
                                                        WHEN claim.cycle = EXCLUDED.cycle THEN claim.first_attempt_at
                                                    END,
                                                    EXCLUDED.first_attempt_at),
                                       attempted_at =
                                           COALESCE(EXCLUDED.attempted_at,
                                                    CASE WHEN claim.cycle = EXCLUDED.cycle THEN claim.attempted_at END),
                                       settled_at =
                                           COALESCE(EXCLUDED.settled_at,
                                                    CASE WHEN claim.cycle = EXCLUDED.cycle THEN claim.settled_at END),
                                       next_due_at = EXCLUDED.next_due_at""",
                           object_id,
                           cycle,
                           attempt,
                           state,
                           logged_at,
                           next_due_at)

    async def subject_of(self, object_id: str) -> Optional[dict]:
        return await self.fetch_one(f"""SELECT
                                            s.*,
                                            c.cycle,
                                            c.attempt,
                                            c.state,
                                            c.first_attempt_at,
                                            c.attempted_at,
                                            c.settled_at,
                                            {self.deadline} AS next_due_at
                                        FROM
                                            {self.schema}.{self.table} AS s LEFT JOIN
                                            {self.schema}.claim AS c ON c.object_id = s.{self.column}
                                        WHERE
                                            s.{self.column} = $1
                                        LIMIT 1""",
                                    object_id)

    async def due(self, now: datetime, lease: timedelta) -> list[str]:
        return [row["object_id"]
                for row in await self.fetch_all(f"""SELECT DISTINCT
                                                        s.{self.column} AS object_id
                                                    FROM
                                                        {self.schema}.{self.table} AS s LEFT JOIN
                                                        {self.schema}.claim AS c ON c.object_id = s.{self.column}
                                                    WHERE
                                                        (c.state = 'attempting' AND
                                                         c.attempted_at <= $1::timestamptz - $2::interval) OR
                                                        (c.state IS DISTINCT FROM 'attempting' AND
                                                         {self.deadline} <= $1::timestamptz) OR
                                                        (c.state IS DISTINCT FROM 'attempting' AND
                                                         c.state IS DISTINCT FROM 'tombstone' AND
                                                         {self.deadline} IS NULL)""",
                                                now,
                                                lease)]


def make_claims(topic: dict,
                storage: Callable[[], Awaitable[ClaimStorage]],
                learned: Callable[[str, dict], Awaitable[None]] = noop) -> tuple:
    def due_at(payload: dict) -> Optional[datetime]:
        return datetime.fromisoformat(payload["next_due_at"]) if payload.get("next_due_at") else None

    def recorded(state: str) -> Callable[..., Awaitable[None]]:
        async def record(object_id: str, payload: dict, emitted_at: datetime) -> None:
            await learned(object_id, payload)
            await (await storage()).record_resolution(object_id,
                                                      payload["cycle"],
                                                      payload["attempt"],
                                                      state,
                                                      emitted_at,
                                                      due_at(payload))

        return record

    handle_events, rebuild, _ = build_projection(topic=topic,
                                                 init=noop,
                                                 on_snapshot_item=noop,
                                                 event_handler_signature=with_emitted_at,
                                                 on_message_type={state: recorded(state)
                                                                  for state in resolution_states()})

    return handle_events, rebuild

