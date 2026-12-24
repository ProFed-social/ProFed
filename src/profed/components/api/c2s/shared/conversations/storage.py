# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime
from typing import Optional

from profed.core.persistence.base_storage import BaseStorage, init_pool
from profed.core.readiness import NotReady


class _storage(BaseStorage):
    async def ensure_schema(self) -> None:
        await self.execute("""CREATE UNLOGGED TABLE IF NOT EXISTS api.conversations
                                  (conversation_id TEXT NOT NULL,
                                   message_id TEXT NOT NULL,
                                   parent TEXT,
                                   message_time TIMESTAMPTZ NOT NULL,
                                   mastodon_id NUMERIC NOT NULL,
                                   PRIMARY KEY (message_id))""")
        await self.execute("""CREATE INDEX IF NOT EXISTS conversations_parent
                              ON api.conversations (parent)""")
        await self.execute("""CREATE INDEX IF NOT EXISTS conversations_conversation
                              ON api.conversations (conversation_id)""")
        await self.execute("""CREATE INDEX IF NOT EXISTS conversations_mastodon_id
                              ON api.conversations (mastodon_id)""")
        await self.execute("""CREATE UNLOGGED TABLE IF NOT EXISTS api.conversation_participants
                                  (conversation_id TEXT NOT NULL,
                                   actor_url TEXT NOT NULL,
                                   begin_with TEXT NOT NULL,
                                   begin_time TIMESTAMPTZ NOT NULL,
                                   PRIMARY KEY (conversation_id, actor_url))""")

    async def record(self,
                     message_url: str,
                     parent: Optional[str],
                     message_time: datetime,
                     mastodon_id: str,
                     sender: str,
                     recipients: list[str]) -> None:
        keep_earliest = """ON CONFLICT (conversation_id, actor_url) DO UPDATE
                           SET begin_with = CASE
                                   WHEN EXCLUDED.begin_time < conversation_participants.begin_time
                                   THEN EXCLUDED.begin_with
                                   ELSE conversation_participants.begin_with END,
                               begin_time = LEAST(EXCLUDED.begin_time,
                                                  conversation_participants.begin_time)"""
        orphans = """conversation_id IN (SELECT conversation_id
                                         FROM api.conversations
                                         WHERE parent = $1 AND message_id = conversation_id)"""

        async def store_message() -> str:
            row = await self.expected_row("""
                INSERT INTO
                    api.conversations (conversation_id, message_id, parent, message_time, mastodon_id)
                VALUES
                    (COALESCE((SELECT
                                   conversation_id
                               FROM
                                   api.conversations
                               WHERE
                                   message_id = $2),
                              $1),
                     $1,
                     $2,
                     $3,
                     $4::numeric)
                ON CONFLICT (message_id) DO UPDATE
                    SET
                        parent = EXCLUDED.parent
                RETURNING
                    conversation_id""",
                                          message_url,
                                          parent,
                                          message_time,
                                          mastodon_id)
            return row["conversation_id"]

        async def add_participants(conversation_id: str) -> None:
            await self.execute(f"""INSERT INTO api.conversation_participants
                                         (conversation_id, actor_url, begin_with, begin_time)
                                   SELECT $1, actor, $2, $3
                                   FROM unnest($4::text[]) AS actor
                                   {keep_earliest}""",
                               conversation_id,
                               message_url,
                               message_time,
                               [sender, *recipients])

        async def merge(conversation_id: str) -> None:
            merged = await self.expected_row(f"""
                WITH
                    consolidated AS
                        (INSERT INTO
                             api.conversation_participants (conversation_id, actor_url, begin_with, begin_time)
                         SELECT
                             $2,
                             actor_url,
                             begin_with,
                             begin_time
                         FROM
                             (SELECT
                                  actor_url,
                                  begin_with,
                                  begin_time,
                                  ROW_NUMBER() OVER (PARTITION BY actor_url ORDER BY begin_time) AS rank
                              FROM
                                  api.conversation_participants
                              WHERE
                                  {orphans}) AS ranked
                         WHERE
                             rank = 1
                         {keep_earliest}
                         RETURNING
                             1)
                SELECT
                    count(*) AS merged
                FROM
                    consolidated""",
                                             message_url,
                                             conversation_id)
            if merged["merged"] == 0:
                return
            await self.execute(f"""DELETE FROM api.conversation_participants WHERE {orphans}""", message_url)
            await self.execute(f"""UPDATE api.conversations SET conversation_id = $2 WHERE {orphans}""",
                               message_url,
                               conversation_id)

        conversation_id = await store_message()
        await add_participants(conversation_id)
        await merge(conversation_id)

    async def recipients_for(self, in_reply_to: str, sender: str) -> list[str]:
        rows = await self.fetch_all("""
            SELECT
                other.actor_url
            FROM
                api.conversations AS msg INNER JOIN
                api.conversation_participants AS other ON other.conversation_id = msg.conversation_id
            WHERE
                msg.message_id = $1 AND
                other.actor_url <> $2
            ORDER BY
                other.begin_time,
                other.actor_url""",
                                    in_reply_to,
                                    sender)
        return [row["actor_url"] for row in rows]

    async def conversations_of(self, actor_url: str, limit: int, max_id: Optional[str]) -> list[dict]:
        return await self.fetch_all("""
            WITH
                readable AS
                    (SELECT
                         c.conversation_id,
                         c.message_id,
                         c.mastodon_id
                     FROM
                         api.conversation_participants AS me INNER JOIN
                         api.conversations AS c ON c.conversation_id = me.conversation_id INNER JOIN
                         api.as_objects AS o ON o.url = c.message_id LEFT JOIN
                         api.private_object_access AS a ON
                             a.object_url = o.url AND
                             a.actor_url = $1
                     WHERE
                         me.actor_url = $1 AND
                         (o.visibility = 'public' OR
                          o.actor_url = $1 OR
                          a.object_url IS NOT NULL)),
                talk AS
                    (SELECT
                         conversation_id,
                         COALESCE(max(mastodon_id) FILTER (WHERE message_id = conversation_id),
                                  min(mastodon_id)) AS id,
                         max(mastodon_id) AS cursor,
                         (array_agg(message_id ORDER BY mastodon_id DESC))[1] AS last_message
                     FROM
                         readable
                     GROUP BY
                         conversation_id)
            SELECT
                talk.id,
                array_agg(other.actor_url
                          ORDER BY COALESCE(other.actor_url = root.actor_url, false) DESC,
                                   other.begin_time,
                                   other.actor_url) AS accounts,
                talk.last_message,
                talk.cursor
            FROM
                talk INNER JOIN
                api.conversation_participants AS other ON
                    other.conversation_id = talk.conversation_id AND
                    other.actor_url <> $1 LEFT JOIN
                api.as_objects AS root ON root.url = talk.conversation_id
            WHERE
                $3::numeric IS NULL OR
                talk.cursor < $3::numeric
            GROUP BY
                talk.id,
                talk.last_message,
                talk.cursor
            ORDER BY
                talk.cursor DESC
            LIMIT $2""",
                                    actor_url,
                                    limit,
                                    max_id)

    async def messages_of(self, mastodon_id: str, viewer: str, limit: int, max_id: Optional[str]) -> list[dict]:
        return await self.fetch_all("""
            WITH
                readable AS NOT MATERIALIZED
                    (SELECT
                         o.*
                     FROM
                         api.as_objects AS o LEFT JOIN
                         api.private_object_access AS a ON
                             a.object_url = o.url AND
                             a.actor_url = $4
                     WHERE
                         o.visibility = 'public' OR
                         o.actor_url = $4 OR
                         a.object_url IS NOT NULL)
            SELECT
                o.mastodon_id,
                o.url,
                o.actor_url,
                o.kind,
                o.status,
                jsonb_build_object('status', o.status,
                                   'actor', o.actor_url,
                                   'url', o.url,
                                   'mastodon_id', o.mastodon_id) AS content,
                CASE WHEN p.url IS NULL OR c.parent = c.conversation_id OR p.mastodon_id = $1::numeric THEN NULL
                     ELSE jsonb_build_object('status', p.status,
                                             'actor', p.actor_url,
                                             'url', p.url,
                                             'mastodon_id', p.mastodon_id)
                END AS parent_content
            FROM
                api.conversations AS c INNER JOIN
                readable AS o ON o.url = c.message_id LEFT JOIN
                readable AS p ON p.url = c.parent
            WHERE
                c.conversation_id = (SELECT
                                         conversation_id
                                     FROM
                                         api.conversations
                                     WHERE
                                         mastodon_id = $1::numeric) AND
                ($3::numeric IS NULL OR o.mastodon_id < $3::numeric)
            ORDER BY
                o.mastodon_id DESC
            LIMIT $2""",
                                    mastodon_id,
                                    limit,
                                    max_id,
                                    viewer)


_instance: _storage | None = None


async def init(config: dict[str, str]) -> None:
    global _instance
    _instance = _storage(await init_pool(config))


async def storage() -> _storage:
    if _instance is None:
        raise NotReady("conversations storage is not initialized.")
    return _instance

