# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from typing import NoReturn, Optional

from profed.core.persistence.base_storage import BaseStorage, init_pool


class OrganizationActorStorage(BaseStorage):
    async def ensure_schema(self) -> None:
        await self.execute("""CREATE UNLOGGED TABLE IF NOT EXISTS organization_actor.organizations
                                  (id TEXT PRIMARY KEY,
                                   handle TEXT NOT NULL,
                                   profile JSONB NOT NULL,
                                   public_key_pem TEXT NOT NULL,
                                   published TEXT NOT NULL)""")

    async def founded(self, organization: dict) -> None:
        await self.execute("""INSERT INTO
                                  organization_actor.organizations
                                      (id, handle, profile, public_key_pem, published)
                              VALUES
                                  ($1, $2, $3, $4, $5)
                              ON CONFLICT (id) DO NOTHING""",
                           organization["id"],
                           organization["handle"],
                           organization["profile"],
                           organization["public_key_pem"],
                           organization["published"])

    async def edited(self, organization: str, changes: dict) -> Optional[dict]:
        return await self.fetch_one("""UPDATE
                                           organization_actor.organizations
                                       SET
                                           profile = profile || $2::jsonb
                                       WHERE
                                           id = $1
                                       RETURNING
                                           id,
                                           handle,
                                           profile,
                                           public_key_pem,
                                           published""",
                                    organization,
                                    changes)

    async def deleted(self, organization: str) -> Optional[dict]:
        return await self.fetch_one("""DELETE FROM
                                           organization_actor.organizations
                                       WHERE
                                           id = $1
                                       RETURNING
                                           handle""",
                                    organization)


def held() -> tuple:
    instance: dict = {}

    def missing() -> NoReturn:
        raise RuntimeError("organization_actor storage not initialised")

    async def init(config: dict) -> None:
        instance["storage"] = OrganizationActorStorage(await init_pool(config))

    async def storage() -> OrganizationActorStorage:
        return instance["storage"] if "storage" in instance else missing()

    return init, storage


init, storage = held()

