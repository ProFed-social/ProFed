# Copyright (C) 2026 Christof Donat
# SPDX-License-Identifier: AGPL-3.0-or-later


async def first_of_each(rows, identity):
    seen: set = set()

    async for row in rows:
        ident = identity(row)

        if ident not in seen:
            seen.add(ident)
            yield row


async def below(rows, max_id):
    async for row in rows:
        if max_id is None or row["mastodon_id"] < max_id:
            yield row


def discussions(rows):
    return first_of_each(rows, lambda row: row["discussion"])


async def timeline_blocks(rows, max_id, limit, build_block):
    emitted = 0

    async for row in below(discussions(rows), max_id):
        block = await build_block(row)

        if block is not None:
            yield block
            emitted += 1

        if emitted >= limit:
            return

