# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime
from typing import Optional

from profed.core.persistence.base_storage import BaseStorage, init_pool
from profed.core.readiness import NotReady
from profed.handles import segments_of


class NamesStorage(BaseStorage):
    async def ensure_schema(self) -> None:
        await self.execute("""CREATE UNLOGGED TABLE IF NOT EXISTS api.organization_names
                                  (parent TEXT NOT NULL,
                                   segment TEXT NOT NULL,
                                   organization TEXT,
                                   claims INTEGER NOT NULL,
                                   released_at TIMESTAMPTZ,
                                   PRIMARY KEY (parent, segment))""")
        await self.execute("""CREATE INDEX IF NOT EXISTS organization_names_organization ON
                                  api.organization_names (organization)""")

    async def claimed(self, organization: str, parent: Optional[str], segment: str) -> None:
        await self.execute("""INSERT INTO
                                  api.organization_names
                                      (parent, segment, organization, claims)
                              VALUES
                                  ($1, $2, $3, 1)
                              ON CONFLICT (parent, segment) DO UPDATE
                                  SET organization = EXCLUDED.organization,
                                      claims = organization_names.claims + 1,
                                      released_at = NULL""",
                           parent or "",
                           segment,
                           organization)

    async def released(self, organizations: list[str], at: datetime) -> None:
        await self.execute("""UPDATE
                                  api.organization_names
                              SET
                                  released_at = $2
                              WHERE
                                  organization = ANY($1::text[]) AND
                                  released_at IS NULL""",
                           organizations,
                           at)

    async def exchanged(self, organization: str, parent: Optional[str], segment: str, at: datetime) -> None:
        await self.released([organization], at)
        await self.claimed(organization, parent, segment)

    async def wasted(self, parent: Optional[str], segment: str) -> None:
        await self.execute("""INSERT INTO
                                  api.organization_names
                                      (parent, segment, organization, claims, released_at)
                              VALUES
                                  ($1, $2, NULL, 1, to_timestamp(0))
                              ON CONFLICT (parent, segment) DO UPDATE
                                  SET claims = organization_names.claims + 1""",
                           parent or "",
                           segment)

    async def claim(self, parent: Optional[str], segment: str) -> Optional[dict]:
        return await self.fetch_one("""SELECT
                                           claims,
                                           released_at
                                       FROM
                                           api.organization_names
                                       WHERE
                                           parent = $1 AND
                                           segment = $2""",
                                    parent or "",
                                    segment)

    async def holder(self, handle: str) -> Optional[str]:
        def found(row: Optional[dict]) -> Optional[str]:
            return row["organization"] if row is not None else None

        return found(await self.fetch_one("""WITH RECURSIVE
                                                 path AS
                                                     (SELECT
                                                          organization,
                                                          1 AS depth
                                                      FROM
                                                          api.organization_names
                                                      WHERE
                                                          parent = '' AND
                                                          segment = ($1::text[])[1]
                                                  UNION ALL
                                                      SELECT
                                                          name.organization,
                                                          path.depth + 1
                                                      FROM
                                                          path
                                                          JOIN api.organization_names AS name ON
                                                              name.parent = path.organization AND
                                                              name.segment = ($1::text[])[path.depth + 1])
                                             SELECT
                                                 organization
                                             FROM
                                                 path
                                             WHERE
                                                 depth = cardinality($1::text[])""",
                                          segments_of(handle)))


def held() -> tuple:
    instance: dict = {}

    def missing() -> NamesStorage:
        raise NotReady("organization names storage not initialized")

    async def init(config: dict) -> None:
        instance["storage"] = NamesStorage(await init_pool(config))

    async def storage() -> NamesStorage:
        return instance["storage"] if "storage" in instance else missing()

    return init, storage


init, storage = held()

