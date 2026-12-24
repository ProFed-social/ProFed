# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from typing import Optional

from profed.core.persistence.base_storage import BaseStorage


class OrganizationTree(BaseStorage):
    def __init__(self, pool, schema: str):
        super().__init__(pool)
        self.schema = schema

    async def ensure_offers(self) -> None:
        await self.execute(f"""CREATE UNLOGGED TABLE IF NOT EXISTS {self.schema}.organization_offers
                                   (organization TEXT PRIMARY KEY,
                                    offer TEXT NOT NULL,
                                    recipient_user TEXT,
                                    recipient_organization TEXT,
                                    initiator TEXT NOT NULL)""")

    def founded_handle(self) -> str:
        return f"""$2::text || COALESCE((SELECT
                                             '.' || above.handle
                                         FROM
                                             {self.schema}.organizations AS above
                                         WHERE
                                             above.id = $3::text),
                                        '_')"""

    def known(self, parameter: str) -> str:
        return f"""EXISTS (SELECT
                               1
                           FROM
                               {self.schema}.organizations AS known
                           WHERE
                               known.id = {parameter}::text)"""

    def reached(self) -> str:
        return f"""WITH RECURSIVE
                       reached AS
                           (SELECT
                                $2::text AS id
                        UNION
                            SELECT
                                belonging.owner
                            FROM
                                reached
                                JOIN (SELECT
                                          id,
                                          owner_organization AS owner
                                      FROM
                                          {self.schema}.organizations
                                      WHERE
                                          owner_organization IS NOT NULL
                                  UNION ALL
                                      SELECT
                                          organization,
                                          recipient_organization
                                      FROM
                                          {self.schema}.organization_offers
                                      WHERE
                                          recipient_organization IS NOT NULL) AS belonging ON
                                    belonging.id = reached.id)"""

    async def is_circular(self, organization: str, target: str) -> bool:
        return await self.fetch_one(f"""{self.reached()}
                                        SELECT
                                            id
                                        FROM
                                            reached
                                        WHERE
                                            id = $1""",
                                    organization,
                                    target) is not None

    async def handles_derived(self, organization: str) -> list[dict]:
        def depth(row: dict) -> int:
            return row["depth"]

        return sorted(await self.fetch_all(f"""WITH RECURSIVE
                                                   below AS
                                                       (SELECT
                                                            own.id,
                                                            own.segment || COALESCE('.' || above.handle, '_') AS handle,
                                                            0 AS depth
                                                        FROM
                                                            {self.schema}.organizations AS own
                                                            LEFT JOIN {self.schema}.organizations AS above ON
                                                                above.id = own.owner_organization
                                                        WHERE
                                                            own.id = $1
                                                    UNION ALL
                                                        SELECT
                                                            child.id,
                                                            child.segment || '.' || below.handle,
                                                            below.depth + 1
                                                        FROM
                                                            {self.schema}.organizations AS child
                                                            JOIN below ON child.owner_organization = below.id)
                                               UPDATE
                                                   {self.schema}.organizations AS organization
                                               SET
                                                   handle = below.handle
                                               FROM
                                                   below
                                               WHERE
                                                   organization.id = below.id
                                               RETURNING
                                                   organization.*,
                                                   below.depth""",
                                           organization),
                      key=depth)

    async def renamed(self, organization: str, parent: Optional[str], segment: str) -> list[dict]:
        return (await self.handles_derived(organization)
                if await self.fetch_one(f"""UPDATE
                                                {self.schema}.organizations
                                            SET
                                                segment = $3
                                            WHERE
                                                id = $1 AND
                                                owner_organization IS NOT DISTINCT FROM $2
                                            RETURNING
                                                id""",
                                        organization,
                                        parent,
                                        segment) is not None else
                [])

    async def offered(self, organization: str, offer: str, recipient: dict, initiator: str) -> None:
        await self.execute(f"""{self.reached()}
                               INSERT INTO
                                   {self.schema}.organization_offers
                                       (organization, offer, recipient_user, recipient_organization, initiator)
                               SELECT
                                   $1::text,
                                   $3::text,
                                   $4::text,
                                   $2::text,
                                   $5::text
                               WHERE
                                   {self.known("$1")} AND
                                   ($2::text IS NULL OR
                                    {self.known("$2")}) AND
                                   $1::text NOT IN (SELECT
                                                        id
                                                    FROM
                                                        reached
                                                    WHERE
                                                        id IS NOT NULL)
                               ON CONFLICT (organization) DO UPDATE
                                   SET offer = EXCLUDED.offer,
                                       recipient_user = EXCLUDED.recipient_user,
                                       recipient_organization = EXCLUDED.recipient_organization,
                                       initiator = EXCLUDED.initiator""",
                           organization,
                           recipient.get("organization"),
                           offer,
                           recipient.get("user"),
                           initiator)

    async def closed(self, organization: str, offer: str) -> None:
        await self.execute(f"""DELETE FROM
                                   {self.schema}.organization_offers
                               WHERE
                                   organization = $1 AND
                                   offer = $2""",
                           organization,
                           offer)

    async def accepted(self, organization: str, offer: str, segment: Optional[str]) -> Optional[dict]:
        async def moved(former: Optional[str]) -> dict:
            return {"former": former, "organizations": await self.handles_derived(organization)}

        previous = await self.fetch_one(f"""UPDATE
                                                {self.schema}.organizations AS organization
                                            SET
                                                owner_user = accepted.recipient_user,
                                                owner_organization = accepted.recipient_organization,
                                                segment = COALESCE($3::text, organization.segment)
                                            FROM
                                                {self.schema}.organization_offers AS accepted,
                                                {self.schema}.organizations AS previous
                                            WHERE
                                                organization.id = $1 AND
                                                previous.id = organization.id AND
                                                accepted.organization = organization.id AND
                                                accepted.offer = $2 AND
                                                ($3::text IS NOT NULL OR organization.owner_organization IS NULL)
                                            RETURNING
                                                previous.owner_organization AS former""",
                                        organization,
                                        offer,
                                        segment)
        await self.closed(organization, offer)
        return await moved(previous["former"]) if previous is not None else None

    async def configured(self, organization: str, admin: str) -> None:
        await self.execute(f"""UPDATE
                                   {self.schema}.organizations
                               SET
                                   owner_user = $2,
                                   owner_organization = NULL
                               WHERE
                                   id = $1""",
                           organization,
                           admin)

    async def deleted(self, organization: str) -> list[dict]:
        def height(row: dict) -> int:
            return -row["depth"]

        gone = sorted(await self.fetch_all(f"""WITH RECURSIVE
                                                   below AS
                                                       (SELECT
                                                            id,
                                                            0 AS depth
                                                        FROM
                                                            {self.schema}.organizations
                                                        WHERE
                                                            id = $1
                                                    UNION ALL
                                                        SELECT
                                                            child.id,
                                                            below.depth + 1
                                                        FROM
                                                            {self.schema}.organizations AS child
                                                            JOIN below ON child.owner_organization = below.id)
                                               DELETE FROM
                                                   {self.schema}.organizations AS organization
                                               USING
                                                   below
                                               WHERE
                                                   organization.id = below.id
                                               RETURNING
                                                   organization.id,
                                                   organization.owner_organization,
                                                   below.depth""",
                                           organization),
                      key=height)
        await self.execute(f"""DELETE FROM
                                   {self.schema}.organization_offers
                               WHERE
                                   organization = ANY($1::text[]) OR
                                   recipient_organization = ANY($1::text[])""",
                           [row["id"] for row in gone])
        return gone

