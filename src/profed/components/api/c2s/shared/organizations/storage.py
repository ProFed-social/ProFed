# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from typing import Optional

from profed.core.persistence.base_storage import BaseStorage, init_pool
from profed.models.scaled_images import still_shown, with_variants


class OrganizationsStorage(BaseStorage):
    async def ensure_schema(self) -> None:
        await self.execute("""CREATE UNLOGGED TABLE IF NOT EXISTS api.organizations
                                  (id TEXT PRIMARY KEY,
                                   handle TEXT NOT NULL UNIQUE,
                                   owner_user TEXT,
                                   owner_organization TEXT,
                                   profile JSONB NOT NULL)""")
        await self.execute("""CREATE UNLOGGED TABLE IF NOT EXISTS api.organization_roles
                                  (organization TEXT NOT NULL,
                                   username TEXT NOT NULL,
                                   role TEXT NOT NULL,
                                   PRIMARY KEY (organization, username, role))""")
        await self.execute("""CREATE UNLOGGED TABLE IF NOT EXISTS api.organization_offers
                                  (organization TEXT PRIMARY KEY,
                                   offer TEXT NOT NULL,
                                   recipient TEXT NOT NULL,
                                   initiator TEXT NOT NULL)""")

    async def founded(self, organization: str, handle: str, owner: dict, profile: dict) -> None:
        await self.execute("""INSERT INTO
                                  api.organizations
                                      (id, handle, owner_user, owner_organization, profile)
                              VALUES
                                  ($1, $2, $3, $4, $5)
                              ON CONFLICT (id) DO NOTHING""",
                           organization,
                           handle,
                           owner.get("user"),
                           owner.get("organization"),
                           profile)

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

    async def offered(self, organization: str, offer: str, recipient: str, initiator: str) -> None:
        await self.execute("""INSERT INTO
                                  api.organization_offers
                                      (organization, offer, recipient, initiator)
                              VALUES
                                  ($1, $2, $3, $4)
                              ON CONFLICT (organization) DO UPDATE
                                  SET offer = EXCLUDED.offer,
                                      recipient = EXCLUDED.recipient,
                                      initiator = EXCLUDED.initiator""",
                           organization,
                           offer,
                           recipient,
                           initiator)

    async def closed(self, organization: str, offer: str) -> None:
        await self.execute("""DELETE FROM
                                  api.organization_offers
                              WHERE
                                  organization = $1 AND
                                  offer = $2""",
                           organization,
                           offer)

    async def accepted(self, organization: str, offer: str) -> None:
        await self.execute("""UPDATE
                                  api.organizations AS o
                              SET
                                  owner_user = t.recipient,
                                  owner_organization = NULL
                              FROM
                                  api.organization_offers AS t
                              WHERE
                                  o.id = $1 AND
                                  t.organization = o.id AND
                                  t.offer = $2""",
                           organization,
                           offer)
        await self.closed(organization, offer)

    async def configured(self, organization: str, admin: str) -> None:
        await self.execute("""UPDATE
                                  api.organizations
                              SET
                                  owner_user = $2,
                                  owner_organization = NULL
                              WHERE
                                  id = $1""",
                           organization,
                           admin)

    async def deleted(self, organization: str) -> None:
        await self.execute("""DELETE FROM
                                  api.organization_offers
                              WHERE
                                  organization = $1""",
                           organization)
        await self.execute("""DELETE FROM
                                  api.organization_roles
                              WHERE
                                  organization = $1""",
                           organization)
        await self.execute("""DELETE FROM
                                  api.organizations
                              WHERE
                                  id = $1""",
                           organization)

    async def organization(self, organization: str) -> Optional[dict]:
        return await self.fetch_one("""SELECT
                                           id,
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

    async def mine(self, username: str) -> list[dict]:
        return await self.fetch_all("""SELECT
                                           o.id,
                                           o.handle,
                                           o.profile,
                                           o.owner_user IS NOT DISTINCT FROM $1 AS owner,
                                           COALESCE(array_agg(r.role ORDER BY r.role)
                                                        FILTER (WHERE r.role IS NOT NULL),
                                                    '{}') AS roles
                                       FROM
                                           api.organizations AS o
                                           LEFT JOIN api.organization_roles AS r ON r.organization = o.id AND
                                                                                   r.username = $1
                                       WHERE
                                           o.owner_user = $1 OR
                                           r.username IS NOT NULL
                                       GROUP BY
                                           o.id
                                       ORDER BY
                                           o.handle""",
                                    username)

    async def offer(self, organization: str) -> Optional[dict]:
        return await self.fetch_one("""SELECT
                                           offer,
                                           recipient,
                                           initiator
                                       FROM
                                           api.organization_offers
                                       WHERE
                                           organization = $1""",
                                    organization)

    async def offers_for(self, username: str) -> list[dict]:
        return await self.fetch_all("""SELECT
                                           o.id,
                                           o.handle,
                                           o.profile,
                                           t.offer,
                                           t.initiator
                                       FROM
                                           api.organization_offers AS t
                                           JOIN api.organizations AS o ON o.id = t.organization
                                       WHERE
                                           t.recipient = $1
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

    async def subtree(self, organization: str) -> list[str]:
        return [row["id"]
                for row in await self.fetch_all("""WITH RECURSIVE below AS
                                                           (SELECT
                                                                id,
                                                                0 AS depth
                                                            FROM
                                                                api.organizations
                                                            WHERE
                                                                id = $1
                                                        UNION ALL
                                                            SELECT
                                                                o.id,
                                                                b.depth + 1
                                                            FROM
                                                                api.organizations AS o
                                                                JOIN below AS b ON o.owner_organization = b.id)
                                                   SELECT
                                                       id
                                                   FROM
                                                       below
                                                   ORDER BY
                                                       depth DESC,
                                                       id""",
                                                organization)]


def held():
    instance = {}

    async def init(config: dict) -> None:
        instance["storage"] = OrganizationsStorage(await init_pool(config))

    async def storage() -> OrganizationsStorage:
        return instance["storage"]

    return init, storage


init, storage = held()

