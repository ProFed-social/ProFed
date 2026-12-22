# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

import logging
from typing import Optional

from profed.core.config import config as app_config
from profed.core.persistence.base_storage import BaseStorage, init_pool
from profed.languages import supported, is_supported
from profed.topics.preferences_topic import privacy_values

logger = logging.getLogger(__name__)


class _Storage(BaseStorage):
    DEFAULT_PRIVACY = "public"
    DEFAULT_SENSITIVE = False
    DEFAULT_LANGUAGE = "en"

    def __init__(self, pool, default_privacy=None, default_sensitive=None, default_language=None):
        self.DEFAULT_PRIVACY = self.DEFAULT_PRIVACY if default_privacy is None else default_privacy
        self.DEFAULT_SENSITIVE = self.DEFAULT_SENSITIVE if default_sensitive is None else default_sensitive
        self.DEFAULT_LANGUAGE = self.DEFAULT_LANGUAGE if default_language is None else default_language
        super().__init__(pool)

    async def ensure_schema(self) -> None:
        await self.execute("""DO $$ BEGIN
                                  CREATE TYPE api.privacy_values
                                      AS ENUM ('public', 'unlisted', 'private', 'direct');
                              EXCEPTION WHEN duplicate_object THEN null;
                              END $$""")
        await self.execute("CREATE UNLOGGED TABLE IF NOT EXISTS api.languages (language TEXT PRIMARY KEY)")
        await self.execute("""INSERT INTO api.languages (language)
                              SELECT unnest($1::text[])
                              ON CONFLICT (language) DO NOTHING""",
                           sorted(supported()))
        await self.execute("""CREATE UNLOGGED TABLE IF NOT EXISTS
                                  api.preferences (username  TEXT               PRIMARY KEY,
                                                   privacy   api.privacy_values NOT NULL,
                                                   sensitive boolean            NOT NULL,
                                                   language  TEXT               NOT NULL
                                                       REFERENCES api.languages)""")

    async def upsert(self, username: str, privacy: str | None, sensitive: bool | None, language: str | None) -> None:
        await self.execute("""INSERT INTO api.preferences (username, privacy, sensitive, language)
                              VALUES ($1,
                                      COALESCE($2::api.privacy_values, $5::api.privacy_values),
                                      COALESCE($3::boolean, $6::boolean),
                                      COALESCE($4, $7))
                              ON CONFLICT (username) DO UPDATE
                                  SET privacy = COALESCE($2::api.privacy_values,
                                                         api.preferences.privacy),
                                      sensitive = COALESCE($3, api.preferences.sensitive),
                                      language = COALESCE($4, api.preferences.language)""",
                           username,
                           privacy,
                           sensitive,
                           language,
                           self.DEFAULT_PRIVACY,
                           self.DEFAULT_SENSITIVE,
                           self.DEFAULT_LANGUAGE)

    async def get(self, username: str) -> dict | None:
        return await self.fetch_one("""SELECT privacy, sensitive, language
                                       FROM (SELECT 1 AS priority,
                                                    privacy::text,
                                                    sensitive,
                                                    language
                                             FROM api.preferences
                                             WHERE username = $1
                                             UNION ALL
                                             SELECT 2, $2, $3, $4) ranked
                                       ORDER BY priority
                                       LIMIT 1""",
                                    username,
                                    self.DEFAULT_PRIVACY,
                                    self.DEFAULT_SENSITIVE,
                                    self.DEFAULT_LANGUAGE)

    async def get_credentials(self, username: str) -> dict | None:
        return await self.fetch_one("""SELECT a.payload,
                                              (SELECT count(*)
                                               FROM api.follows
                                               WHERE following = $1 AND state = 'requested')
                                                  AS follow_requests_count,
                                              COALESCE(p.privacy::text, $2) AS privacy,
                                              COALESCE(p.sensitive, $3) AS sensitive,
                                              COALESCE(p.language, $4) AS language
                                       FROM api.c2s_actor a
                                       LEFT JOIN api.preferences p ON p.username = a.username
                                       WHERE a.username = $1""",
                                    username,
                                    self.DEFAULT_PRIVACY,
                                    self.DEFAULT_SENSITIVE,
                                    self.DEFAULT_LANGUAGE)


_instance: _Storage | None = None


def configured_defaults() -> tuple[Optional[str], Optional[bool], Optional[str]]:
    def configured(key: str):
        return app_config().get("preferences", {}).get(key)

    def rejected(message: str, value) -> None:
        logger.warning(message, value)

    def privacy(value) -> Optional[str]:
        return (rejected("Configured default privacy %r is invalid", value)
                if value is not None and value not in privacy_values() else
                value)

    def sensitive(value) -> Optional[bool]:
        return (str(value).lower() in ("true", "1", "yes", "on")
                if value is not None and not isinstance(value, bool) else
                value)

    def language(value) -> Optional[str]:
        return (rejected("Configured default language %r is not supported", value)
                if value is not None and not is_supported(value) else
                value)

    return (privacy(configured("default_privacy")),
            sensitive(configured("default_sensitive")),
            language(configured("default_language")))


async def init(config: dict) -> None:
    global _instance
    _instance = _Storage(await init_pool(config), *configured_defaults())


async def storage() -> _Storage:
    if _instance is None:
        raise RuntimeError("preferences storage not initialised")
    return _instance

