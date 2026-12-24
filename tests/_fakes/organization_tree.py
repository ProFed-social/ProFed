# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later


class FakeOrganizationTree:
    def __init__(self, rows=(), offers=None):
        self.rows = {row["id"]: dict(row) for row in rows}
        self.offer_rows = dict(offers or {})

    async def ensure_schema(self):
        return None

    def handle_of(self, organization):
        def continued(row):
            return (f"{row['segment']}_"
                    if row["owner_organization"] not in self.rows else
                    f"{row['segment']}.{self.handle_of(row['owner_organization'])}")

        return continued(self.rows[organization])

    def below(self, organization):
        def levels(level):
            return ([level, *levels([row["id"] for row in self.rows.values() if row["owner_organization"] in level])]
                    if level else
                    [])

        return [found for level in levels([organization] if organization in self.rows else []) for found in level]

    def handles_derived(self, organization):
        for changed in self.below(organization):
            self.rows[changed]["handle"] = self.handle_of(changed)
        return [self.rows[changed] for changed in self.below(organization)]

    def owners_of(self, organization):
        return {owner
                for owner in ((self.rows.get(organization) or {}).get("owner_organization"),
                              (self.offer_rows.get(organization) or {}).get("recipient_organization"))
                if owner is not None}

    async def is_circular(self, organization, target):
        def reached(found):
            more = found | {owner for one in found for owner in self.owners_of(one)}
            return found if more == found else reached(more)

        return organization in reached({target})

    async def renamed(self, organization, parent, segment):
        row = self.rows.get(organization)
        if row is None or row["owner_organization"] != parent:
            return []
        row["segment"] = segment
        return self.handles_derived(organization)

    async def offered(self, organization, offer, recipient, initiator):
        target = recipient.get("organization")
        if (organization in self.rows and
                (target is None or target in self.rows and not await self.is_circular(organization, target))):
            self.offer_rows[organization] = {"offer": offer,
                                             "recipient_user": recipient.get("user"),
                                             "recipient_organization": target,
                                             "initiator": initiator}

    async def closed(self, organization, offer):
        if (self.offer_rows.get(organization) or {}).get("offer") == offer:
            del self.offer_rows[organization]

    async def accepted(self, organization, offer, segment):
        row = self.rows.get(organization)
        current = self.offer_rows.get(organization)
        if row is None or current is None or current["offer"] != offer:
            return None
        await self.closed(organization, offer)
        if segment is None and row["owner_organization"] is not None:
            return None
        former = row["owner_organization"]
        row.update(segment=segment or row["segment"],
                   owner_user=current["recipient_user"],
                   owner_organization=current["recipient_organization"])
        return {"former": former, "organizations": self.handles_derived(organization)}

    async def configured(self, organization, admin):
        if organization in self.rows:
            self.rows[organization].update(owner_user=admin, owner_organization=None)

    async def deleted(self, organization):
        gone = [self.rows.pop(found) for found in self.below(organization)[::-1]]
        self.offer_rows = {offered: offer
                           for offered, offer in self.offer_rows.items()
                           if offered in self.rows and offer["recipient_organization"] in (None, *self.rows)}
        return gone

