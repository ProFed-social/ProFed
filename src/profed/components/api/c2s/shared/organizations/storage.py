# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from typing import Optional

from profed.core.persistence.base_storage import init_pool
from profed.federation.organization_tree import OrganizationTree
from profed.models.scaled_images import still_shown, with_variants


class OrganizationsStorage(OrganizationTree):
    async def ensure_schema(self) -> None:
        await self.execute("""CREATE UNLOGGED TABLE IF NOT EXISTS api.organizations
                                  (id TEXT PRIMARY KEY,
                                   segment TEXT NOT NULL,
                                   handle TEXT NOT NULL,
                                   owner_user TEXT,
                                   owner_organization TEXT,
                                   profile JSONB NOT NULL)""")
        await self.execute("""CREATE INDEX IF NOT EXISTS organizations_handle ON api.organizations (handle)""")
        await self.execute("""CREATE UNLOGGED TABLE IF NOT EXISTS api.organization_roles
                                  (organization TEXT NOT NULL,
                                   username TEXT NOT NULL,
                                   role TEXT NOT NULL,
                                   PRIMARY KEY (organization, username, role))""")
        await self.ensure_offers()

    async def founded(self, organization: str, segment: str, owner: dict, profile: dict) -> bool:
        return await self.fetch_one(f"""INSERT INTO
                                            api.organizations
                                                (id, segment, handle, owner_user, owner_organization, profile)
                                        SELECT
                                            $1::text,
                                            $2::text,
                                            {self.founded_handle()},
                                            $4::text,
                                            $3::text,
                                            $5::jsonb
                                        WHERE
                                            $3::text IS NULL OR
                                            {self.known("$3")}
                                        ON CONFLICT (id) DO NOTHING
                                        RETURNING
                                            id""",
                                    organization,
                                    segment,
                                    owner.get("organization"),
                                    owner.get("user"),
                                    profile) is not None

    async def edited(self, organization: str, changes: dict) -> None:
        await self.execute("""UPDATE
                                  api.organizations
                              SET
                                  profile = profile || $2::jsonb
                              WHERE
                                  id = $1""",
                           organization,
                           changes)

    async def scaled(self, organization: str, media_id: str, variants: set[str]) -> None:
        await self.execute(f"""UPDATE
                                   api.organizations
                               SET
                                   profile = {with_variants()}
                               WHERE
                                   id = $1 AND
                                   {still_shown()}""",
                           organization,
                           media_id,
                           variants)

    async def granted(self, organization: str, username: str, role: str) -> None:
        await self.execute("""INSERT INTO
                                  api.organization_roles
                                      (organization, username, role)
                              VALUES
                                  ($1, $2, $3)
                              ON CONFLICT (organization, username, role) DO NOTHING""",
                           organization,
                           username,
                           role)

    async def revoked(self, organization: str, username: str, role: str) -> None:
        await self.execute("""DELETE FROM
                                  api.organization_roles
                              WHERE
                                  organization = $1 AND
                                  username = $2 AND
                                  role = $3""",
                           organization,
                           username,
                           role)

    async def deleted(self, organization: str) -> list[dict]:
        gone = await super().deleted(organization)
        await self.execute("""DELETE FROM
                                  api.organization_roles
                              WHERE
                                  organization = ANY($1::text[])""",
                           [row["id"] for row in gone])
        return gone

    async def organization(self, organization: str) -> Optional[dict]:
        return await self.fetch_one("""SELECT
                                           id,
                                           segment,
                                           handle,
                                           owner_user,
                                           owner_organization,
                                           profile
                                       FROM
                                           api.organizations
                                       WHERE
                                           id = $1""",
                                    organization)

    async def by_handle(self, handle: str) -> Optional[dict]:
        return await self.fetch_one("""SELECT
                                           id,
                                           segment,
                                           handle,
                                           owner_user,
                                           owner_organization,
                                           profile
                                       FROM
                                           api.organizations
                                       WHERE
                                           handle = $1""",
                                    handle)

    async def roles_in(self, username: str, organization: str) -> set[str]:
        return {row["role"]
                for row in await self.fetch_all("""SELECT
                                                       role
                                                   FROM
                                                       api.organization_roles
                                                   WHERE
                                                       organization = $1 AND
                                                       username = $2""",
                                                organization,
                                                username)}

    async def roles(self, organization: str) -> list[dict]:
        return await self.fetch_all("""SELECT
                                           username,
                                           role
                                       FROM
                                           api.organization_roles
                                       WHERE
                                           organization = $1
                                       ORDER BY
                                           username,
                                           role""",
                                    organization)

    async def _seen_by(self, username: str, condition: str, *more: str) -> list[dict]:
        return await self.fetch_all(f"""SELECT
                                            o.id,
                                            o.handle,
                                            o.profile,
                                            o.owner_user,
                                            o.owner_organization,
                                            o.owner_user IS NOT DISTINCT FROM $1 AS owner,
                                            COALESCE(array_agg(r.role ORDER BY r.role)
                                                         FILTER (WHERE r.role IS NOT NULL),
                                                     '{{}}') AS roles
                                        FROM
                                            api.organizations AS o
                                            LEFT JOIN api.organization_roles AS r ON r.organization = o.id AND
                                                                                    r.username = $1
                                        WHERE
                                            {condition}
                                        GROUP BY
                                            o.id
                                        ORDER BY
                                            o.handle""",
                                    username,
                                    *more)

    async def mine(self, username: str) -> list[dict]:
        return await self._seen_by(username, "o.owner_user = $1 OR r.username IS NOT NULL")

    async def children_for(self, organization: str, username: str) -> list[dict]:
        return await self._seen_by(username, "o.owner_organization = $2", organization)

    async def offer(self, organization: str) -> Optional[dict]:
        return await self.fetch_one("""SELECT
                                           t.offer,
                                           t.recipient_user,
                                           t.recipient_organization,
                                           recipient.handle AS recipient_handle,
                                           t.initiator
                                       FROM
                                           api.organization_offers AS t
                                           LEFT JOIN api.organizations AS recipient ON
                                               recipient.id = t.recipient_organization
                                       WHERE
                                           t.organization = $1""",
                                    organization)

    async def offers_for(self, username: str) -> list[dict]:
        return await self.fetch_all("""SELECT
                                           o.id,
                                           o.segment,
                                           o.handle,
                                           o.profile,
                                           t.offer,
                                           t.recipient_user,
                                           t.recipient_organization,
                                           recipient.handle AS recipient_handle,
                                           t.initiator
                                       FROM
                                           api.organization_offers AS t
                                           JOIN api.organizations AS o ON o.id = t.organization
                                           LEFT JOIN api.organizations AS recipient ON
                                               recipient.id = t.recipient_organization
                                       WHERE
                                           t.recipient_user = $1 OR
                                           EXISTS (SELECT
                                                       1
                                                   FROM
                                                       api.organizations AS answering
                                                       LEFT JOIN api.organization_roles AS r ON
                                                           r.organization = answering.id AND
                                                           r.username = $1 AND
                                                           r.role = 'manager'
                                                   WHERE
                                                       answering.id IN (recipient.id, recipient.owner_organization) AND
                                                       (answering.owner_user = $1 OR
                                                        r.username IS NOT NULL))
                                       ORDER BY
                                           o.handle""",
                                    username)

    async def children(self, organization: str) -> list[dict]:
        return await self.fetch_all("""SELECT
                                           id,
                                           handle,
                                           profile
                                       FROM
                                           api.organizations
                                       WHERE
                                           owner_organization = $1
                                       ORDER BY
                                           handle""",
                                    organization)


def held():
    instance = {}

    async def init(config: dict) -> None:
        instance["storage"] = OrganizationsStorage(await init_pool(config), "api")

    async def storage() -> OrganizationsStorage:
        return instance["storage"]

    return init, storage


init, storage = held()

