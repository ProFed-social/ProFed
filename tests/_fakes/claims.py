# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later


class FakeClaimStorage:
    def __init__(self):
        self.claims = {}

    def subjects(self) -> dict:
        raise NotImplementedError

    def deadline_of(self, object_id):
        return self.claims.get(object_id, {}).get("next_due_at")

    async def record_resolution(self, object_id, cycle, attempt, state, logged_at, next_due_at):
        def of_the_cycle(known):
            return known if known.get("cycle") == cycle else {}

        def times(before, started, settled):
            return {"first_attempt_at": before.get("first_attempt_at") or started,
                    "attempted_at": started or before.get("attempted_at"),
                    "settled_at": settled or before.get("settled_at")}

        self.claims[object_id] = {"cycle": cycle,
                                  "attempt": attempt,
                                  "state": state,
                                  "next_due_at": next_due_at,
                                  **times(of_the_cycle(self.claims.get(object_id, {})),
                                          logged_at if state == "attempting" else None,
                                          None if state == "attempting" else logged_at)}

    async def subject_of(self, object_id):
        def nobody_claimed():
            return dict.fromkeys(("cycle", "attempt", "state", "first_attempt_at", "attempted_at", "settled_at"))

        return ({**self.subjects()[object_id],
                 **self.claims.get(object_id, nobody_claimed()),
                 "next_due_at": self.deadline_of(object_id)}
                if object_id in self.subjects() else
                None)

    async def due(self, now, lease):
        def is_due(claim, deadline):
            return (claim["attempted_at"] <= now - lease
                    if claim.get("state") == "attempting" else
                    claim.get("state") != "tombstone"
                    if deadline is None else
                    deadline <= now)

        return [object_id
                for object_id in sorted(self.subjects())
                if is_due(self.claims.get(object_id, {}), self.deadline_of(object_id))]

