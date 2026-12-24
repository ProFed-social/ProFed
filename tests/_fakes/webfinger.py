# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later


class FakeWebfingerStorage:
    def __init__(self, names=None, former=None):
        self.names = dict(names or {})
        self.former = dict(former or {})

    async def ensure_schema(self):
        pass

    async def named(self, username, handle):
        self.names[username] = handle

    async def deleted(self, username):
        self.names.pop(username, None)

    async def username_of(self, handle):
        return next((username for username, known in self.names.items() if known == handle), self.former.get(handle))

    async def handle_of(self, username):
        return self.names.get(username)

