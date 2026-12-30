# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime, timedelta
from typing import Optional

from profed.core.persistence.base_storage import init_pool
from profed.federation.claims import ClaimStorage


class RemoteOutboxesStorage(ClaimStorage):
    def __init__(self, pool):
        super().__init__(pool,
                         schema="remote_outboxes",
                         table="actor",
                         column="actor_url",
                         deadline="""CASE
                                         WHEN c.state IN ('attempting', 'failed', 'tombstone') THEN c.next_due_at
                                         ELSE s.due_at
                                     END""")

    async def ensure_schema(self, min_wait: timedelta) -> None:
        await self.execute("""CREATE UNLOGGED TABLE IF NOT EXISTS remote_outboxes.follow
                                  (username TEXT NOT NULL,
                                   actor_url TEXT NOT NULL,
                                   followed_at TIMESTAMPTZ NOT NULL,
                                   PRIMARY KEY (username, actor_url))""")
        await self.execute("""CREATE INDEX IF NOT EXISTS follow_actor ON remote_outboxes.follow (actor_url)""")
        await self.execute("""CREATE UNLOGGED TABLE IF NOT EXISTS remote_outboxes.outbox
                                  (actor_url TEXT NOT NULL,
                                   outbox_url TEXT NOT NULL,
                                   PRIMARY KEY (actor_url))""")
        await self.execute("""CREATE UNLOGGED TABLE IF NOT EXISTS remote_outboxes.arrival
                                  (actor_url TEXT NOT NULL,
                                   first_heard_at TIMESTAMPTZ NOT NULL,
                                   heard_at TIMESTAMPTZ NOT NULL,
                                   PRIMARY KEY (actor_url))""")
        await self.execute("""CREATE UNLOGGED TABLE IF NOT EXISTS remote_outboxes.silence
                                  (actor_url TEXT NOT NULL,
                                   since TIMESTAMPTZ NOT NULL,
                                   until TIMESTAMPTZ NOT NULL,
                                   PRIMARY KEY (actor_url, since))""")
        await self.execute("""CREATE UNLOGGED TABLE IF NOT EXISTS remote_outboxes.received
                                  (username TEXT NOT NULL,
                                   object_key TEXT NOT NULL,
                                   arrived_at TIMESTAMPTZ NOT NULL,
                                   PRIMARY KEY (username, object_key))""")
        await self.execute("""CREATE INDEX IF NOT EXISTS received_time ON remote_outboxes.received (arrived_at)""")
        await self.execute("""CREATE UNLOGGED TABLE IF NOT EXISTS remote_outboxes.look
                                  (actor_url TEXT NOT NULL,
                                   looked_at TIMESTAMPTZ NOT NULL,
                                   next_due_at TIMESTAMPTZ NOT NULL,
                                   PRIMARY KEY (actor_url))""")
        await self.execute("""CREATE UNLOGGED TABLE IF NOT EXISTS remote_outboxes.profile
                                  (username TEXT NOT NULL,
                                   document JSONB NOT NULL,
                                   PRIMARY KEY (username))""")
        await self.ensure_claims()
        await self.ensure_arrivals()
        await self.ensure_deadlines(min_wait)

    async def ensure_arrivals(self) -> None:
        await self.execute("""
            CREATE OR REPLACE FUNCTION remote_outboxes.record_arrival(p_actor_url TEXT,
                                                                      p_username TEXT,
                                                                      p_object_key TEXT,
                                                                      p_arrived_at TIMESTAMPTZ,
                                                                      p_min_wait INTERVAL,
                                                                      p_kept_from TIMESTAMPTZ)
            RETURNS void LANGUAGE plpgsql AS $fn$
            BEGIN
                INSERT INTO
                    remote_outboxes.silence (actor_url, since, until)
                SELECT
                    a.actor_url,
                    a.heard_at,
                    p_arrived_at
                FROM
                    remote_outboxes.arrival AS a
                WHERE
                    a.actor_url = p_actor_url AND
                    a.heard_at + p_min_wait < p_arrived_at;

                INSERT INTO
                    remote_outboxes.arrival (actor_url, first_heard_at, heard_at)
                VALUES
                    (p_actor_url, p_arrived_at, p_arrived_at)
                ON CONFLICT (actor_url) DO UPDATE
                    SET
                        heard_at = GREATEST(arrival.heard_at, EXCLUDED.heard_at);

                INSERT INTO
                    remote_outboxes.received (username, object_key, arrived_at)
                SELECT
                    p_username,
                    p_object_key,
                    p_arrived_at
                WHERE
                    p_object_key IS NOT NULL AND
                    p_arrived_at >= p_kept_from
                ON CONFLICT DO NOTHING;
            END
            $fn$""")

    async def ensure_deadlines(self, min_wait: timedelta) -> None:
        await self.execute(f"""
            CREATE OR REPLACE VIEW remote_outboxes.actor AS
            SELECT
                f.actor_url,
                o.outbox_url,
                GREATEST(a.heard_at, f.followed_at) AS heard_at,
                first_due.since,
                first_due.due_at
            FROM
                (SELECT
                     actor_url,
                     min(followed_at) AS followed_at
                 FROM
                     remote_outboxes.follow
                 GROUP BY
                     actor_url) AS f JOIN
                remote_outboxes.outbox AS o ON o.actor_url = f.actor_url LEFT JOIN
                remote_outboxes.arrival AS a ON a.actor_url = f.actor_url LEFT JOIN
                remote_outboxes.look AS l ON l.actor_url = f.actor_url CROSS JOIN LATERAL
                (SELECT
                     d.since,
                     d.due_at
                 FROM
                     (SELECT
                          quiet.since,
                          quiet.until,
                          CASE
                              WHEN quiet.since < l.looked_at THEN l.next_due_at
                              ELSE quiet.since + make_interval(secs => {min_wait.total_seconds()})
                          END AS due_at
                      FROM
                          (SELECT
                               GREATEST(s.since, f.followed_at) AS since,
                               s.until
                           FROM
                               remote_outboxes.silence AS s
                           WHERE
                               s.actor_url = f.actor_url AND
                               s.until > GREATEST(f.followed_at, l.looked_at)
                           UNION ALL
                           SELECT
                               f.followed_at,
                               a.first_heard_at
                           WHERE
                               a.first_heard_at > GREATEST(f.followed_at, l.looked_at)
                           UNION ALL
                           SELECT
                               GREATEST(a.heard_at, f.followed_at),
                               NULL) AS quiet) AS d
                 WHERE
                     d.until IS NULL OR
                     d.until > d.due_at
                 ORDER BY
                     d.due_at
                 LIMIT 1) AS first_due""")

    async def follow(self, username: str, actor_url: str, followed_at: datetime) -> None:
        await self.execute("""INSERT INTO
                                  remote_outboxes.follow (username, actor_url, followed_at)
                              VALUES
                                  ($1, $2, $3)
                              ON CONFLICT DO NOTHING""",
                           username,
                           actor_url,
                           followed_at)

    async def unfollow(self, username: str, actor_url: str) -> None:
        await self.execute("""DELETE FROM
                                  remote_outboxes.follow
                              WHERE
                                  username = $1 AND
                                  actor_url = $2""",
                           username,
                           actor_url)

    async def remember_outbox(self, actor_url: str, outbox_url: str) -> None:
        await self.execute("""INSERT INTO
                                  remote_outboxes.outbox (actor_url, outbox_url)
                              VALUES
                                  ($1, $2)
                              ON CONFLICT (actor_url) DO UPDATE
                                  SET
                                      outbox_url = EXCLUDED.outbox_url""",
                           actor_url,
                           outbox_url)

    async def record_arrival(self,
                             actor_url: str,
                             username: str,
                             object_key: Optional[str],
                             arrived_at: datetime,
                             min_wait: timedelta,
                             kept_from: datetime) -> None:
        await self.execute("""SELECT
                                  remote_outboxes.record_arrival($1, $2, $3, $4, $5, $6)""",
                           actor_url,
                           username,
                           object_key,
                           arrived_at,
                           min_wait,
                           kept_from)

    async def forget_received(self, kept_from: datetime) -> None:
        await self.execute("""DELETE FROM
                                  remote_outboxes.received
                              WHERE
                                  arrived_at < $1""",
                           kept_from)

    async def record_look(self, actor_url: str, looked_at: datetime, next_due_at: datetime) -> None:
        await self.execute("""INSERT INTO
                                  remote_outboxes.look (actor_url, looked_at, next_due_at)
                              VALUES
                                  ($1, $2, $3)
                              ON CONFLICT (actor_url) DO UPDATE
                                  SET
                                      looked_at = EXCLUDED.looked_at,
                                      next_due_at = EXCLUDED.next_due_at""",
                           actor_url,
                           looked_at,
                           next_due_at)

    async def remember_profile(self, username: str, document: dict) -> None:
        await self.execute("""INSERT INTO
                                  remote_outboxes.profile (username, document)
                              VALUES
                                  ($1, $2)
                              ON CONFLICT (username) DO UPDATE
                                  SET
                                      document = EXCLUDED.document""",
                           username,
                           document)

    async def forget_profile(self, username: str) -> None:
        await self.execute("""DELETE FROM
                                  remote_outboxes.profile
                              WHERE
                                  username = $1""",
                           username)

    async def followers_of(self, actor_url: str) -> list[dict]:
        return await self.fetch_all("""SELECT
                                           username,
                                           followed_at
                                       FROM
                                           remote_outboxes.follow
                                       WHERE
                                           actor_url = $1
                                       ORDER BY
                                           username""",
                                    actor_url)

    async def received_by(self, usernames: list[str], object_keys: list[str]) -> set[tuple[str, str]]:
        return {(row["username"], row["object_key"])
                for row in await self.fetch_all("""SELECT
                                                       username,
                                                       object_key
                                                   FROM
                                                       remote_outboxes.received
                                                   WHERE
                                                       username = ANY($1::text[]) AND
                                                       object_key = ANY($2::text[])""",
                                                usernames,
                                                object_keys)}

    async def profile_of_one(self, usernames: list[str]) -> Optional[dict]:
        return await self.fetch_one("""SELECT
                                           username,
                                           document
                                       FROM
                                           remote_outboxes.profile
                                       WHERE
                                           username = ANY($1::text[])
                                       ORDER BY
                                           username
                                       LIMIT 1""",
                                    usernames)


_instance: Optional[RemoteOutboxesStorage] = None


async def init(config: dict) -> None:
    global _instance
    _instance = RemoteOutboxesStorage(await init_pool(config))


async def storage() -> RemoteOutboxesStorage:
    if _instance is None:
        raise RuntimeError("remote_outboxes storage not initialised")

    return _instance

