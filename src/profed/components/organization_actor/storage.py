# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from typing import NoReturn, Optional

from profed.core.persistence.base_storage import BaseStorage, init_pool
from profed.models.scaled_images import still_shown, with_variants


class OrganizationActorStorage(BaseStorage):
    async def ensure_schema(self) -> None:
        await self.execute("""CREATE UNLOGGED TABLE IF NOT EXISTS organization_actor.organizations
                                  (id TEXT PRIMARY KEY,
                                   handle TEXT NOT NULL,
                                   profile JSONB NOT NULL,
                                   public_key_pem TEXT NOT NULL,
                                   published TEXT NOT NULL,
                                   parent TEXT)""")

    async def founded(self, organization: dict) -> None:
        await self.execute("""INSERT INTO
                                  organization_actor.organizations
                                      (id, handle, profile, public_key_pem, published, parent)
                              VALUES
                                  ($1, $2, $3, $4, $5, $6)
                              ON CONFLICT (id) DO NOTHING""",
                           organization["id"],
                           organization["handle"],
                           organization["profile"],
                           organization["public_key_pem"],
                           organization["published"],
                           organization.get("parent"))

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

    async def scaled(self, organization: str, media_id: str, variants: set[str]) -> Optional[dict]:
        return await self.fetch_one(f"""UPDATE
                                            organization_actor.organizations
                                        SET
                                            profile = {with_variants()}
                                        WHERE
                                            id = $1 AND
                                            {still_shown()}
                                        RETURNING
                                            id,
                                            handle,
                                            profile,
                                            public_key_pem,
                                            published""",
                                    organization,
                                    media_id,
                                    variants)

    async def deleted(self, organization: str) -> Optional[dict]:
        return await self.fetch_one("""DELETE FROM
                                           organization_actor.organizations
                                       WHERE
                                           id = $1
                                       RETURNING
                                           handle,
                                           parent""",
                                    organization)

    async def organization(self, organization: str) -> Optional[dict]:
        return await self.fetch_one("""SELECT
                                           id,
                                           handle,
                                           profile,
                                           public_key_pem,
                                           published
                                       FROM
                                           organization_actor.organizations
                                       WHERE
                                           id = $1""",
                                    organization)

    async def relatives(self, organization: str) -> dict:
        def shaped(found: Optional[dict]) -> dict:
            return ({"parent": found["parent"], "children": list(found["children"])}
                    if found is not None else
                    {"parent": None, "children": []})

        return shaped(await self.fetch_one("""SELECT
                                                  (SELECT
                                                       above.handle
                                                   FROM
                                                       organization_actor.organizations AS above
                                                   WHERE
                                                       above.id = own.parent) AS parent,
                                                  ARRAY(SELECT
                                                            below.handle
                                                        FROM
                                                            organization_actor.organizations AS below
                                                        WHERE
                                                            below.parent = own.id
                                                        ORDER BY
                                                            below.handle) AS children
                                              FROM
                                                  organization_actor.organizations AS own
                                              WHERE
                                                  own.id = $1""",
                                           organization))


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

