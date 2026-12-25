# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later

from .organization_tree import FakeOrganizationTree


class FakeOrganizations(FakeOrganizationTree):
    def __init__(self, rows=(), roles=(), offers=None):
        super().__init__(rows, offers)
        self.role_rows = set(roles)

    async def organization(self, organization):
        return self.rows.get(organization)

    async def by_handle(self, handle):
        return next((row for row in self.rows.values() if row["handle"] == handle), None)

    async def roles_in(self, username, organization):
        return {role for at, user, role in self.role_rows if at == organization and user == username}

    async def roles(self, organization):
        return [{"username": user, "role": role}
                for at, user, role in sorted(self.role_rows)
                if at == organization]

    async def _seen_by(self, username, rows):
        return [{**row,
                 "owner": row["owner_user"] == username,
                 "roles": sorted(await self.roles_in(username, row["id"]))}
                for row in sorted(rows, key=lambda row: row["handle"])]

    async def mine(self, username):
        return await self._seen_by(username,
                                   [row
                                    for row in self.rows.values()
                                    if row["owner_user"] == username or await self.roles_in(username, row["id"])])

    async def children_for(self, organization, username):
        return await self._seen_by(username, await self.children(organization))

    async def offer(self, organization):
        def shown(offer):
            return {**offer, "recipient_handle": self.rows.get(offer["recipient_organization"], {}).get("handle")}

        return shown(self.offer_rows[organization]) if organization in self.offer_rows else None

    async def offers_for(self, username):
        def answers(recipient):
            return recipient["owner_user"] == username or (recipient["id"], username, "manager") in self.role_rows

        return [{**self.rows[organization], **(await self.offer(organization) or {})}
                for organization, offer in self.offer_rows.items()
                if (offer["recipient_user"] == username or
                    offer["recipient_organization"] is not None and
                    answers(self.rows[offer["recipient_organization"]]))]

    async def children(self, organization):
        return sorted((row for row in self.rows.values() if row["owner_organization"] == organization),
                      key=lambda row: row["handle"])


def organization_row(organization_id: str = "o1",
                     handle: str = "amce_",
                     owner_user: str | None = "alice",
                     owner_organization: str | None = None,
                     **profile):
    return {"id": organization_id,
            "segment": handle[:-1].split(".")[0],
            "handle": handle,
            "owner_user": owner_user,
            "owner_organization": owner_organization,
            "profile": {"name": "AMCE Solutions", **profile}}


class FakeOrganizationNames:
    def __init__(self, claims=None, holders=None):
        self.claims = dict(claims or {})
        self.holders = dict(holders or {})

    async def claim(self, parent, segment):
        return self.claims.get((parent, segment))

    async def holder(self, handle):
        return self.holders.get(handle)

