# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later


class FakeOrganizations:
    def __init__(self, rows=(), roles=(), offers=None):
        self.rows = {row["id"]: row for row in rows}
        self.role_rows = set(roles)
        self.offer_rows = dict(offers or {})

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

    async def mine(self, username):
        return [{**row,
                 "owner": row["owner_user"] == username,
                 "roles": sorted(await self.roles_in(username, row["id"]))}
                for row in sorted(self.rows.values(), key=lambda row: row["handle"])
                if row["owner_user"] == username or await self.roles_in(username, row["id"])]

    async def offer(self, organization):
        return self.offer_rows.get(organization)

    async def offers_for(self, username):
        return [{**self.rows[organization], "offer": offer["offer"], "initiator": offer["initiator"]}
                for organization, offer in self.offer_rows.items()
                if offer["recipient"] == username]

    async def children(self, organization):
        return sorted((row for row in self.rows.values() if row["owner_organization"] == organization),
                      key=lambda row: row["handle"])

    async def subtree(self, organization):
        def below(at):
            return [found
                    for row in self.rows.values()
                    if row["owner_organization"] == at
                    for found in below(row["id"])] + [at]

        return below(organization)


def organization_row(organization_id: str = "o1",
                     handle: str = "amce_",
                     owner_user: str | None = "alice",
                     owner_organization: str | None = None,
                     **profile):
    return {"id": organization_id,
            "handle": handle,
            "owner_user": owner_user,
            "owner_organization": owner_organization,
            "profile": {"name": "AMCE Solutions", **profile}}

