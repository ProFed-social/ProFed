# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from typing import NoReturn, Optional

from profed.core.persistence.base_storage import init_pool
from profed.federation.organization_tree import OrganizationTree
from profed.models.scaled_images import still_shown, with_variants


class OrganizationActorStorage(OrganizationTree):
    async def ensure_schema(self) -> None:
        await self.execute("""CREATE UNLOGGED TABLE IF NOT EXISTS organization_actor.organizations
                                  (id TEXT PRIMARY KEY,
                                   segment TEXT NOT NULL,
                                   handle TEXT NOT NULL,
                                   profile JSONB NOT NULL,
                                   public_key_pem TEXT NOT NULL,
                                   published TEXT NOT NULL,
                                   owner_user TEXT,
                                   owner_organization TEXT)""")
        await self.ensure_offers()

    async def founded(self, organization: dict) -> Optional[dict]:
        return await self.fetch_one(f"""INSERT INTO
                                            organization_actor.organizations
                                                (id,
                                                 segment,
                                                 handle,
                                                 profile,
                                                 public_key_pem,
                                                 published,
                                                 owner_organization)
                                        SELECT
                                            $1::text,
                                            $2::text,
                                            {self.founded_handle()},
                                            $4::jsonb,
                                            $5::text,
                                            $6::text,
                                            $3::text
                                        WHERE
                                            $3::text IS NULL OR
                                            {self.known("$3")}
                                        ON CONFLICT (id) DO NOTHING
                                        RETURNING
                                            id,
                                            handle,
                                            profile,
                                            public_key_pem,
                                            published,
                                            owner_organization""",
                                    organization["id"],
                                    organization["segment"],
                                    organization.get("owner_organization"),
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
                                                       above.id
                                                   FROM
                                                       organization_actor.organizations AS above
                                                   WHERE
                                                       above.id = own.owner_organization) AS parent,
                                                  ARRAY(SELECT
                                                            below.id
                                                        FROM
                                                            organization_actor.organizations AS below
                                                        WHERE
                                                            below.owner_organization = own.id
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
        instance["storage"] = OrganizationActorStorage(await init_pool(config), "organization_actor")

    async def storage() -> OrganizationActorStorage:
        return instance["storage"] if "storage" in instance else missing()

    return init, storage


init, storage = held()

